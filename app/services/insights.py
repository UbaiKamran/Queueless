"""Manager figures for a rolling window, plus the staffing recommendation."""
import csv
import io
import sqlite3

from app import clock
from app.db import snapshot
from app.services import engine

BUCKET = 1800


def _share(part: int | None, whole: int) -> float | None:
    return round((part or 0) / whole, 3) if whole else None


def _round(value: float | None) -> int | None:
    return None if value is None else round(value)


def overview(conn: sqlite3.Connection, hours: int) -> dict:
    now = clock.now()
    since = now - hours * 3600
    with snapshot(conn):
        floor = engine.load_floor(conn)
        starts = floor.simulate()
        total = conn.execute(
            "SELECT COUNT(*) AS n, AVG(wait_seconds) AS wait, AVG(duration_seconds) AS service, "
            "SUM(on_target) AS on_target FROM service_log WHERE finished_at >= ?", (since,),
        ).fetchone()
        (no_shows,) = conn.execute(
            "SELECT COUNT(*) FROM tickets WHERE status = 'skipped' AND completed_at >= ?", (since,)
        ).fetchone()
        serving = conn.execute("SELECT COUNT(*) FROM tickets WHERE status = 'serving'").fetchone()[0]

        waiting_by_queue: dict[int, list[int]] = {}
        at_risk = []
        for t in conn.execute(
            f"SELECT id, token_code, queue_id, queued_at, due_at, priority FROM tickets WHERE status = 'waiting' "
            f"ORDER BY {engine.CALL_ORDER}"
        ):
            waiting_by_queue.setdefault(t["queue_id"], []).append(now - t["queued_at"])
            start = starts.get(t["id"])
            if start is None or now + start > t["due_at"]:
                at_risk.append({
                    "token": t["token_code"], "queue_id": t["queue_id"], "priority": t["priority"],
                    "waited_seconds": now - t["queued_at"],
                    "late_by_seconds": None if start is None else round(now + start - t["due_at"]),
                })

        services = []
        for q in conn.execute(
            """
            SELECT q.id, q.name, q.prefix, q.accepting, COUNT(s.id) AS served, AVG(s.wait_seconds) AS wait,
                   AVG(s.duration_seconds) AS service, SUM(s.on_target) AS on_target
            FROM queues q LEFT JOIN service_log s ON s.queue_id = q.id AND s.finished_at >= ?
            GROUP BY q.id ORDER BY q.id
            """, (since,),
        ):
            line = waiting_by_queue.get(q["id"], [])
            services.append({
                "id": q["id"], "name": q["name"], "prefix": q["prefix"], "accepting": bool(q["accepting"]),
                "waiting": len(line), "longest_wait_seconds": max(line, default=0), "served": q["served"],
                "average_wait_seconds": _round(q["wait"]), "average_service_seconds": _round(q["service"]),
                "on_target": _share(q["on_target"], q["served"]),
            })

        counters = [
            {**dict(r), "average_service_seconds": _round(r["average_service_seconds"])} for r in conn.execute(
                """
                SELECT c.id, c.name, c.status, t.token_code AS serving_token, t.called_at,
                       COUNT(s.id) AS served, AVG(s.duration_seconds) AS average_service_seconds
                FROM counters c
                LEFT JOIN tickets t ON t.counter_id = c.id AND t.status = 'serving'
                LEFT JOIN service_log s ON s.counter_id = c.id AND s.finished_at >= ?
                GROUP BY c.id ORDER BY c.id
                """, (since,),
            )
        ]
        flow = _flow(conn, since, now)
    served = total["n"]
    return {
        "hours": hours, "server_time": now,
        "waiting": len(floor.waiting), "serving": serving, "served": served,
        "average_wait_seconds": _round(total["wait"]), "average_service_seconds": _round(total["service"]),
        "on_target": _share(total["on_target"], served), "no_show_rate": _share(no_shows, served + no_shows),
        "services": services, "counters": counters, "flow": flow, "at_risk": at_risk,
        "recommendation": floor.best_counter_to_open(),
    }


def _flow(conn: sqlite3.Connection, since: int, now: int) -> list[dict]:
    first = since // BUCKET * BUCKET + BUCKET  # drop the partial bucket at the old end
    buckets = {at: {"at": at, "arrived": 0, "served": 0} for at in range(first, now + 1, BUCKET)}
    for column, sql in (
        ("arrived", "SELECT created_at / :b * :b, COUNT(*) FROM tickets WHERE created_at >= :s GROUP BY 1"),
        ("served", "SELECT finished_at / :b * :b, COUNT(*) FROM service_log WHERE finished_at >= :s GROUP BY 1"),
    ):
        for at, n in conn.execute(sql, {"b": BUCKET, "s": first}):
            if at in buckets:
                buckets[at][column] = n
    return list(buckets.values())


def export_csv(conn: sqlite3.Connection, hours: int) -> str:
    """Completed services, without names or ID numbers."""
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(["finished_at", "token", "service", "counter", "priority", "wait_seconds", "service_seconds",
                     "within_target"])
    for r in conn.execute(
        """
        SELECT datetime(s.finished_at, 'unixepoch', 'localtime'), t.token_code, q.name, c.name, s.priority,
               s.wait_seconds, s.duration_seconds, s.on_target
        FROM service_log s JOIN tickets t ON t.id = s.ticket_id JOIN queues q ON q.id = s.queue_id
        JOIN counters c ON c.id = s.counter_id WHERE s.finished_at >= ? ORDER BY s.id
        """, (clock.now() - hours * 3600,),
    ):
        # A leading =, +, - or @ would run as a formula when the file is opened in a spreadsheet.
        writer.writerow([f"'{v}" if isinstance(v, str) and v[:1] in "=+-@" else v for v in r])
    return out.getvalue()
