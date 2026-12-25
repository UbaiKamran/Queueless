"""Ticket state machine.

    waiting --call--> serving --serve--> served
       |                 |-----skip----> skipped --restore--> waiting
       |                 |---transfer--> waiting (another service)
       '---- cancel -----'-------------> cancelled

Every arrow is one conditional UPDATE. If the row is no longer in the expected state, nothing
changes and the caller gets a 409, so no request can process a ticket twice.
"""
import secrets
import sqlite3

from app import clock, config
from app.db import transaction
from app.errors import ApiError
from app.services import events
from app.services.engine import CALL_ORDER
from app.sites import Site


def format_token(prefix: str, number: int) -> str:
    return f"{prefix}-{number:03d}"


def _issue_token(conn: sqlite3.Connection, q: sqlite3.Row) -> tuple[str, str]:
    """Next token for this queue. Numbers restart each day; a code still in use is skipped, never reused."""
    day = clock.today()
    number = q["next_number"] if q["number_day"] == day else 1
    while conn.execute(
        "SELECT 1 FROM tickets WHERE token_code = ? AND (business_day = ? OR status IN ('waiting', 'serving'))",
        (format_token(q["prefix"], number), day),
    ).fetchone():
        number += 1
    conn.execute("UPDATE queues SET next_number = ?, number_day = ? WHERE id = ?", (number + 1, day, q["id"]))
    return format_token(q["prefix"], number), day


def expire_stale(conn: sqlite3.Connection) -> None:
    """Clear people left over from a previous day. Call inside a transaction."""
    for t in conn.execute(
        "UPDATE tickets SET status = 'cancelled', completed_at = ? WHERE status = 'waiting' AND queued_at < ? "
        "RETURNING id, token_code, queue_id",
        (clock.now(), clock.now() - config.STALE_AFTER_SECONDS),
    ).fetchall():
        events.record(conn, "expired", "system", t)


def join(conn: sqlite3.Connection, site: Site, queue_id: int, customer_ref: str | None = None,
         priority: str | None = None, name: str | None = None, note: str | None = None, red_flag: bool = False,
         client_key: str | None = None, by_staff: bool = False, actor: str = "self-service") -> dict:
    level = site.priority(priority)
    if not by_staff and not level.self_service:
        raise ApiError(403, "priority_needs_staff", f"{level.label} has to be set by a member of staff")
    if red_flag:
        if site.red_flag_priority is None:
            raise ApiError(400, "validation_error", "red_flag: not used in this edition")
        flagged = site.priority(site.red_flag_priority)
        level = max(level, flagged, key=lambda p: p.tier)
    now = clock.now()
    with transaction(conn):
        if client_key:
            again = conn.execute("SELECT * FROM tickets WHERE client_key = ?", (client_key,)).fetchone()
            if again:
                return dict(again)  # same request retried: hand back the same ticket
        expire_stale(conn)
        q = conn.execute("SELECT * FROM queues WHERE id = ?", (queue_id,)).fetchone()
        if q is None:
            raise ApiError(404, "queue_not_found", f"queue {queue_id} does not exist")
        if not q["accepting"]:
            raise ApiError(409, "queue_paused", f"{q['name']} is not taking new tickets right now")
        _check_not_already_in(conn, queue_id, customer_ref)
        token, day = _issue_token(conn, q)
        t = conn.execute(
            """
            INSERT INTO tickets(public_key, client_key, token_code, business_day, queue_id, name, customer_ref, note,
                                red_flag, priority, tier, due_at, status, created_at, queued_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'waiting', ?, ?) RETURNING *
            """,
            (secrets.token_urlsafe(12), client_key, token, day, queue_id, name, customer_ref, note, int(red_flag),
             level.code, level.tier, now + level.target_minutes * 60, now, now),
        ).fetchone()
        events.record(conn, "joined", actor, t, detail="red flag" if red_flag else "")
    return dict(t)


def _check_not_already_in(conn: sqlite3.Connection, queue_id: int, customer_ref: str | None, own_id: int = 0) -> None:
    if customer_ref is not None and conn.execute(
        "SELECT 1 FROM tickets WHERE queue_id = ? AND customer_ref = ? AND id != ? "
        "AND status IN ('waiting', 'serving')",
        (queue_id, customer_ref, own_id),
    ).fetchone():
        raise ApiError(409, "duplicate_customer", "this person already has an active ticket in this queue")


def get_by_token(conn: sqlite3.Connection, token: str) -> dict:
    """Codes repeat across days, so prefer the active ticket, then the newest."""
    row = conn.execute(
        "SELECT * FROM tickets WHERE token_code = ? ORDER BY status IN ('waiting', 'serving') DESC, id DESC LIMIT 1",
        (token.upper(),),
    ).fetchone()
    if row is None:
        raise ApiError(404, "ticket_not_found", f"ticket {token.upper()} does not exist")
    return dict(row)


def get_by_key(conn: sqlite3.Connection, key: str) -> dict:
    row = conn.execute("SELECT * FROM tickets WHERE public_key = ?", (key,)).fetchone()
    if row is None:
        raise ApiError(404, "ticket_not_found", "this ticket does not exist")
    return dict(row)


def call_next(conn: sqlite3.Connection, counter_id: int, actor: str = "system") -> dict:
    now = clock.now()
    with transaction(conn):
        expire_stale(conn)
        c = conn.execute("SELECT status FROM counters WHERE id = ?", (counter_id,)).fetchone()
        if c is None:
            raise ApiError(404, "counter_not_found", f"counter {counter_id} does not exist")
        if c["status"] != "open":
            raise ApiError(409, "counter_closed", "a closed counter cannot call anyone; open it first")
        busy = conn.execute(
            "SELECT token_code FROM tickets WHERE counter_id = ? AND status = 'serving'", (counter_id,)
        ).fetchone()
        if busy:
            raise ApiError(409, "counter_busy", f"this counter is still serving {busy[0]}; finish that ticket first")
        t = conn.execute(
            f"""
            UPDATE tickets SET status = 'serving', counter_id = :c, called_at = :now, call_count = call_count + 1
            WHERE id = (SELECT id FROM tickets
                        WHERE status = 'waiting'
                          AND queue_id IN (SELECT queue_id FROM counter_queues WHERE counter_id = :c)
                        ORDER BY {CALL_ORDER} LIMIT 1)
              AND status = 'waiting'
            RETURNING *
            """,
            {"c": counter_id, "now": now},
        ).fetchone()
        if t is None:
            raise ApiError(404, "no_waiting_customers", "nobody is waiting in this counter's queues")
        events.record(conn, "called", actor, t, counter_id=counter_id)
    return dict(t)


def _refusal(conn: sqlite3.Connection, ticket_id: int, action: str, counter_id: int | None = None) -> ApiError:
    """Why a conditional update matched nothing."""
    t = conn.execute("SELECT * FROM tickets WHERE id = ?", (ticket_id,)).fetchone()
    if t["status"] == "serving" and counter_id is not None and t["counter_id"] != counter_id:
        return ApiError(409, "wrong_counter", f"{t['token_code']} is being served by another counter")
    return ApiError(409, "invalid_state", f"cannot {action} a ticket that is {t['status']}")


def _require_counter(conn: sqlite3.Connection, counter_id: int) -> None:
    if not conn.execute("SELECT 1 FROM counters WHERE id = ?", (counter_id,)).fetchone():
        raise ApiError(404, "counter_not_found", f"counter {counter_id} does not exist")


def _log_service(conn: sqlite3.Connection, t: dict | sqlite3.Row, counter_id: int, now: int) -> None:
    conn.execute(
        "INSERT INTO service_log(ticket_id, queue_id, counter_id, priority, finished_at, wait_seconds, "
        "duration_seconds, on_target) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (t["id"], t["queue_id"], counter_id, t["priority"], now, max(0, t["called_at"] - t["queued_at"]),
         max(0, now - t["called_at"]), int(t["called_at"] <= t["due_at"])),
    )


def _finish(conn: sqlite3.Connection, token: str, counter_id: int, status: str, action: str, actor: str) -> dict:
    now = clock.now()
    with transaction(conn):
        _require_counter(conn, counter_id)
        tid = get_by_token(conn, token)["id"]
        t = conn.execute(
            "UPDATE tickets SET status = ?, completed_at = ? "
            "WHERE id = ? AND status = 'serving' AND counter_id = ? RETURNING *",
            (status, now, tid, counter_id),
        ).fetchone()
        if t is None:
            raise _refusal(conn, tid, action, counter_id)
        if status == "served":
            _log_service(conn, t, counter_id, now)
        events.record(conn, status, actor, t, counter_id=counter_id)
    return dict(t)


def serve(conn: sqlite3.Connection, token: str, counter_id: int, actor: str = "system") -> dict:
    return _finish(conn, token, counter_id, "served", "serve", actor)


def skip(conn: sqlite3.Connection, token: str, counter_id: int, actor: str = "system") -> dict:
    return _finish(conn, token, counter_id, "skipped", "skip", actor)


def recall(conn: sqlite3.Connection, token: str, counter_id: int, actor: str = "system") -> dict:
    """Announce the current ticket again."""
    with transaction(conn):
        _require_counter(conn, counter_id)
        tid = get_by_token(conn, token)["id"]
        t = conn.execute(
            "UPDATE tickets SET call_count = call_count + 1 "
            "WHERE id = ? AND status = 'serving' AND counter_id = ? RETURNING *",
            (tid, counter_id),
        ).fetchone()
        if t is None:
            raise _refusal(conn, tid, "recall", counter_id)
        events.record(conn, "recalled", actor, t, counter_id=counter_id)
    return dict(t)


def restore(conn: sqlite3.Connection, token: str, actor: str = "system") -> dict:
    """Bring back a no-show who turned up late, with their original deadline."""
    now = clock.now()
    with transaction(conn):
        before = get_by_token(conn, token)
        _check_not_already_in(conn, before["queue_id"], before["customer_ref"], before["id"])
        t = conn.execute(
            "UPDATE tickets SET status = 'waiting', counter_id = NULL, called_at = NULL, completed_at = NULL "
            "WHERE id = ? AND status = 'skipped' AND completed_at >= ? RETURNING *",
            (before["id"], now - config.RESTORE_WINDOW_SECONDS),
        ).fetchone()
        if t is None:
            if before["status"] == "skipped":
                raise ApiError(409, "restore_expired", "too much time has passed; issue a new ticket instead")
            raise _refusal(conn, before["id"], "restore")
        events.record(conn, "restored", actor, t)
    return dict(t)


def transfer(conn: sqlite3.Connection, site: Site, token: str, queue_id: int, counter_id: int | None = None,
             actor: str = "system") -> dict:
    """Send someone on to another service, keeping their token.

    From a counter: that visit counts as served, and the next wait gets half the usual target because
    the person has already queued once. From the waiting list (picked the wrong service): nothing about
    their arrival or deadline changes.
    """
    now = clock.now()
    with transaction(conn):
        before = get_by_token(conn, token)
        q = conn.execute("SELECT * FROM queues WHERE id = ?", (queue_id,)).fetchone()
        if q is None:
            raise ApiError(404, "queue_not_found", f"queue {queue_id} does not exist")
        if before["queue_id"] == queue_id:
            raise ApiError(409, "same_queue", f"{before['token_code']} is already in {q['name']}")
        _check_not_already_in(conn, queue_id, before["customer_ref"], before["id"])
        if counter_id is not None:
            _require_counter(conn, counter_id)
            half_target = site.priority(before["priority"]).target_minutes * 30
            t = conn.execute(
                "UPDATE tickets SET status = 'waiting', queue_id = ?, counter_id = NULL, called_at = NULL, "
                "queued_at = ?, due_at = ? WHERE id = ? AND status = 'serving' AND counter_id = ? RETURNING *",
                (queue_id, now, now + half_target, before["id"], counter_id),
            ).fetchone()
            if t is not None:
                _log_service(conn, before, counter_id, now)
        else:
            t = conn.execute(
                "UPDATE tickets SET queue_id = ? WHERE id = ? AND status = 'waiting' RETURNING *",
                (queue_id, before["id"]),
            ).fetchone()
        if t is None:
            raise _refusal(conn, before["id"], "transfer", counter_id)
        events.record(conn, "transferred", actor, t, counter_id=counter_id, detail=f"to {q['name']}")
    return dict(t)


def set_priority(conn: sqlite3.Connection, site: Site, token: str, priority: str, actor: str = "system") -> dict:
    """Reassess someone who is waiting. In a hospital this is triage, and it clears the red flag."""
    level = site.priority(priority)
    with transaction(conn):
        before = get_by_token(conn, token)
        t = conn.execute(
            "UPDATE tickets SET priority = ?, tier = ?, due_at = queued_at + ?, red_flag = 0 "
            "WHERE id = ? AND status = 'waiting' RETURNING *",
            (level.code, level.tier, level.target_minutes * 60, before["id"]),
        ).fetchone()
        if t is None:
            raise _refusal(conn, before["id"], "change the priority of")
        events.record(conn, "prioritised", actor, t,
                      detail=f"{site.priority(before['priority']).label} to {level.label}")
    return dict(t)


def ask_sooner(conn: sqlite3.Connection, site: Site, ticket_id: int, priority: str | None, red_flag: bool) -> dict:
    """The ticket holder's optional second tap: a self-service priority, or a danger sign.

    Staff have the last word on priority: once they have set it, the holder cannot change it again.
    A danger sign can always be reported, and never lowers a level staff have given.
    """
    if red_flag:
        if site.red_flag_priority is None:
            raise ApiError(400, "validation_error", "red_flag: not used in this edition")
        level = site.priority(site.red_flag_priority)
    else:
        if priority is None:
            raise ApiError(400, "validation_error", "priority: choose one, or report a danger sign")
        level = site.priority(priority)
        if not level.self_service:
            raise ApiError(403, "priority_needs_staff", f"{level.label} has to be set by a member of staff")
    with transaction(conn):
        before = conn.execute("SELECT * FROM tickets WHERE id = ?", (ticket_id,)).fetchone()
        if red_flag:
            level = max(site.priority(before["priority"]), level, key=lambda p: p.tier)
        elif events.staff_prioritised(conn, ticket_id):
            raise ApiError(409, "staff_decided", "a member of staff has already set your priority; please ask them")
        t = conn.execute(
            "UPDATE tickets SET priority = ?, tier = ?, due_at = MIN(due_at, queued_at + ?), red_flag = red_flag | ? "
            "WHERE id = ? AND status = 'waiting' RETURNING *",
            (level.code, level.tier, level.target_minutes * 60, int(red_flag), ticket_id),
        ).fetchone()
        if t is None:
            raise _refusal(conn, ticket_id, "change")
        events.record(conn, "asked_sooner", "self-service", t, detail="danger sign" if red_flag else level.label)
    return dict(t)


def cancel(conn: sqlite3.Connection, ticket_id: int, actor: str = "system") -> dict:
    with transaction(conn):
        t = conn.execute(
            "UPDATE tickets SET status = 'cancelled', completed_at = ? "
            "WHERE id = ? AND status IN ('waiting', 'serving') RETURNING *",
            (clock.now(), ticket_id),
        ).fetchone()
        if t is None:
            raise _refusal(conn, ticket_id, "cancel")
        events.record(conn, "cancelled", actor, t)
    return dict(t)


def delay(conn: sqlite3.Connection, ticket_id: int) -> dict:
    """The person needs more time: push their own deadline back so others go first."""
    with transaction(conn):
        t = conn.execute(
            "UPDATE tickets SET due_at = MAX(due_at, ?) + ?, delays = delays + 1 "
            "WHERE id = ? AND status = 'waiting' AND delays < ? RETURNING *",
            (clock.now(), config.DELAY_SECONDS, ticket_id, config.MAX_DELAYS),
        ).fetchone()
        if t is None:
            row = conn.execute("SELECT status FROM tickets WHERE id = ?", (ticket_id,)).fetchone()
            if row["status"] == "waiting":
                raise ApiError(409, "delay_limit", f"you can only ask for more time {config.MAX_DELAYS} times")
            raise _refusal(conn, ticket_id, "delay")
        events.record(conn, "delayed", "self-service", t)
    return dict(t)
