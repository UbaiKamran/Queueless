"""Read models. Public views carry tokens only; names and notes appear only in staff views."""
import sqlite3

from app import clock, config
from app.db import get_meta, snapshot
from app.services import engine, events
from app.services.queues import get_queue, list_queues
from app.sites import Site

NO_ESTIMATE = {"eta_seconds": None, "eta_low_seconds": None, "eta_high_seconds": None}
AT_COUNTER = {"eta_seconds": 0, "eta_low_seconds": 0, "eta_high_seconds": 0}


def site_config(conn: sqlite3.Connection, site: Site) -> dict:
    return {
        **site.public_dict(),
        "name": get_meta(conn, "name", site.default_name),
        "demo": config.demo_mode(),
        "server_time": clock.now(),
    }


def ticket_view(conn: sqlite3.Connection, t: dict) -> dict:
    """Full ticket for staff, with live position and estimate."""
    position = ahead = reason = None
    estimate = NO_ESTIMATE
    if t["status"] == "waiting":
        floor = engine.load_floor(conn)
        position = floor.positions().get(t["id"])
        ahead = position - 1 if position else None
        estimate = floor.estimates().get(t["id"], NO_ESTIMATE)
        if estimate is NO_ESTIMATE:
            reason = engine.NO_OPEN_COUNTER
    elif t["status"] == "serving":
        estimate = AT_COUNTER
    return {
        "token": t["token_code"], "key": t["public_key"], "queue_id": t["queue_id"],
        "name": t["name"], "customer_ref": t["customer_ref"], "note": t["note"],
        "red_flag": bool(t["red_flag"]), "priority": t["priority"], "status": t["status"],
        "counter_id": t["counter_id"], "position": position, "ahead": ahead, **estimate, "eta_reason": reason,
        "created_at": t["created_at"], "queued_at": t["queued_at"], "due_at": t["due_at"],
        "called_at": t["called_at"], "completed_at": t["completed_at"],
        "call_count": t["call_count"], "delays_left": config.MAX_DELAYS - t["delays"],
    }


def visitor_view(conn: sqlite3.Connection, site: Site, t: dict) -> dict:
    """What the ticket holder sees: their ticket, where to go and the stops so far."""
    with snapshot(conn):
        view = ticket_view(conn, t)
        q = get_queue(conn, t["queue_id"])
        counter = conn.execute("SELECT name FROM counters WHERE id = ?", (t["counter_id"],)).fetchone()
        view.update(
            queue={k: q[k] for k in ("id", "name", "prefix", "location", "bring")},
            counter=counter[0] if counter else None,
            journey=events.journey(conn, t["id"]),
            can_ask_sooner=t["status"] == "waiting" and t["priority"] == site.default_priority
            and not events.staff_prioritised(conn, t["id"]),
            restore_seconds=config.RESTORE_WINDOW_SECONDS,
            server_time=clock.now(),
        )
    return view


def services(conn: sqlite3.Connection, site: Site) -> list[dict]:
    """Queues with what someone joining right now could expect."""
    target = site.priority(None).target_minutes * 60
    with snapshot(conn):
        floor = engine.load_floor(conn)
        waiting = [w.queue_id for w in floor.waiting]
        return [
            {**q, "waiting": waiting.count(q["id"]), "covered": floor.is_covered(q["id"]),
             **(floor.estimate_new(q["id"], target) or NO_ESTIMATE)}
            for q in list_queues(conn)
        ]


def queue_status(conn: sqlite3.Connection, queue_id: int) -> dict:
    with snapshot(conn):
        q = get_queue(conn, queue_id)
        floor = engine.load_floor(conn)
        estimates = floor.estimates()
        rows = conn.execute(
            f"SELECT id, token_code, priority FROM tickets WHERE queue_id = ? AND status = 'waiting' "
            f"ORDER BY {engine.CALL_ORDER}", (queue_id,),
        )
        waiting = [
            {"token": t["token_code"], "position": i, "priority": t["priority"],
             **estimates.get(t["id"], NO_ESTIMATE)}
            for i, t in enumerate(rows, start=1)
        ]
        serving = [dict(r) for r in conn.execute(
            "SELECT token_code AS token, counter_id, called_at AS since FROM tickets "
            "WHERE queue_id = ? AND status = 'serving' ORDER BY called_at, id", (queue_id,),
        )]
        counters = [dict(r) for r in conn.execute(
            """
            SELECT c.id, c.name, c.status, t.token_code AS serving_token
            FROM counters c JOIN counter_queues cq ON cq.counter_id = c.id
            LEFT JOIN tickets t ON t.counter_id = c.id AND t.status = 'serving'
            WHERE cq.queue_id = ? ORDER BY c.id
            """, (queue_id,),
        )]
        counts = dict.fromkeys(("waiting", "serving", "served", "skipped", "cancelled"), 0)
        counts.update(conn.execute(
            "SELECT status, COUNT(*) FROM tickets WHERE queue_id = ? GROUP BY status", (queue_id,)
        ).fetchall())
    open_counters = sum(c["status"] == "open" for c in counters)
    return {
        "queue": {k: q[k] for k in ("id", "name", "prefix")},
        "open_counters": open_counters,
        "eta_reason": None if open_counters else engine.NO_OPEN_COUNTER,
        "serving": serving, "waiting": waiting, "counters": counters, "counts": counts,
    }


def board(conn: sqlite3.Connection, site: Site) -> dict:
    """The waiting-room screen."""
    with snapshot(conn):
        now_serving = [dict(r) for r in conn.execute(
            """
            SELECT t.token_code AS token, t.called_at, t.call_count, t.queue_id, q.name AS queue,
                   q.location, c.name AS counter,
                   (SELECT MAX(id) FROM events e WHERE e.ticket_id = t.id AND e.type IN ('called', 'recalled')) AS call_id
            FROM tickets t JOIN counters c ON c.id = t.counter_id JOIN queues q ON q.id = t.queue_id
            WHERE t.status = 'serving' ORDER BY call_id DESC
            """
        )]
        tokens: dict[int, list[str]] = {}
        for r in conn.execute(
            f"SELECT queue_id, token_code FROM tickets WHERE status = 'waiting' ORDER BY {engine.CALL_ORDER}"
        ):
            tokens.setdefault(r[0], []).append(r[1])
        floor = engine.load_floor(conn)
        target = site.priority(None).target_minutes * 60
        queues = [
            {"id": q["id"], "name": q["name"], "prefix": q["prefix"], "location": q["location"],
             "waiting": len(tokens.get(q["id"], [])), "next": tokens.get(q["id"], [])[:4],
             "covered": floor.is_covered(q["id"]), **(floor.estimate_new(q["id"], target) or NO_ESTIMATE)}
            for q in list_queues(conn)
        ]
    return {"serving": now_serving, "queues": queues, "server_time": clock.now()}


def desk(conn: sqlite3.Connection, counter_id: int) -> dict:
    """Everything one member of staff needs on screen."""
    from app.services.counters import get_counter

    with snapshot(conn):
        counter = get_counter(conn, counter_id)
        floor = engine.load_floor(conn)
        estimates = floor.estimates()
        pace = next(c.pace for c in floor.counters if c.id == counter_id)
        rows = conn.execute(
            f"SELECT * FROM tickets WHERE status = 'waiting' AND queue_id IN "
            f"(SELECT queue_id FROM counter_queues WHERE counter_id = ?) ORDER BY {engine.CALL_ORDER}", (counter_id,),
        )
        waiting = [_staff_row(t, estimates) for t in rows]
        current = conn.execute(
            "SELECT * FROM tickets WHERE counter_id = ? AND status = 'serving'", (counter_id,)
        ).fetchone()
        missed = [
            {"token": r["token_code"], "name": r["name"], "queue_id": r["queue_id"], "skipped_at": r["completed_at"]}
            for r in conn.execute(
                "SELECT * FROM tickets WHERE status = 'skipped' AND completed_at >= ? AND queue_id IN "
                "(SELECT queue_id FROM counter_queues WHERE counter_id = ?) ORDER BY completed_at DESC",
                (clock.now() - config.RESTORE_WINDOW_SECONDS, counter_id),
            )
        ]
        done = conn.execute(
            "SELECT COUNT(*), AVG(duration_seconds) FROM service_log WHERE counter_id = ? AND finished_at >= ?",
            (counter_id, clock.now() - config.STALE_AFTER_SECONDS // 2),
        ).fetchone()
        current_view = None
        if current:
            expected = pace.get(current["queue_id"])
            current_view = {
                **_staff_row(current, {}), "called_at": current["called_at"], "call_count": current["call_count"],
                "expected_seconds": round(expected[0]) if expected else None,
                "journey": events.journey(conn, current["id"]),
            }
    return {
        "counter": counter, "current": current_view, "waiting": waiting, "missed": missed,
        "served": done[0], "average_seconds": round(done[1]) if done[1] is not None else None,
        "server_time": clock.now(),
    }


def _staff_row(t: sqlite3.Row, estimates: dict) -> dict:
    return {
        "token": t["token_code"], "name": t["name"], "customer_ref": t["customer_ref"], "note": t["note"],
        "priority": t["priority"], "red_flag": bool(t["red_flag"]), "queue_id": t["queue_id"],
        "queued_at": t["queued_at"], "due_at": t["due_at"],
        "eta_seconds": estimates.get(t["id"], NO_ESTIMATE)["eta_seconds"],
    }
