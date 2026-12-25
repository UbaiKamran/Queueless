import sqlite3

from app.db import transaction
from app.errors import ApiError
from app.services import events


def _set_queues(conn: sqlite3.Connection, counter_id: int, queue_ids: list[int]) -> None:
    for qid in queue_ids:
        if not conn.execute("SELECT 1 FROM queues WHERE id = ?", (qid,)).fetchone():
            raise ApiError(404, "queue_not_found", f"queue {qid} does not exist")
    conn.execute("DELETE FROM counter_queues WHERE counter_id = ?", (counter_id,))
    conn.executemany("INSERT INTO counter_queues VALUES (?, ?)", [(counter_id, q) for q in queue_ids])


def _check_name(conn: sqlite3.Connection, name: str, own_id: int = 0) -> None:
    if conn.execute("SELECT 1 FROM counters WHERE name = ? AND id != ?", (name, own_id)).fetchone():
        raise ApiError(409, "duplicate_counter_name", "a counter with this name already exists")


def create_counter(conn: sqlite3.Connection, name: str, queue_ids: list[int], actor: str = "system") -> dict:
    with transaction(conn):
        _check_name(conn, name)
        cur = conn.execute("INSERT INTO counters(name) VALUES (?)", (name,))
        _set_queues(conn, cur.lastrowid, queue_ids)
        events.record(conn, "counter_created", actor, counter_id=cur.lastrowid, detail=name)
    return get_counter(conn, cur.lastrowid)


def get_counter(conn: sqlite3.Connection, counter_id: int) -> dict:
    row = conn.execute("SELECT id, name, status FROM counters WHERE id = ?", (counter_id,)).fetchone()
    if row is None:
        raise ApiError(404, "counter_not_found", f"counter {counter_id} does not exist")
    serving = conn.execute(
        "SELECT token_code FROM tickets WHERE counter_id = ? AND status = 'serving'", (counter_id,)
    ).fetchone()
    queue_ids = [r[0] for r in conn.execute(
        "SELECT queue_id FROM counter_queues WHERE counter_id = ? ORDER BY queue_id", (counter_id,)
    )]
    return {**dict(row), "queue_ids": queue_ids, "serving_token": serving[0] if serving else None}


def list_counters(conn: sqlite3.Connection) -> list[dict]:
    ids = [r[0] for r in conn.execute("SELECT id FROM counters ORDER BY id")]
    return [get_counter(conn, i) for i in ids]


def update_counter(conn: sqlite3.Connection, counter_id: int, status: str | None = None, name: str | None = None,
                   queue_ids: list[int] | None = None, actor: str = "system") -> dict:
    with transaction(conn):
        get_counter(conn, counter_id)
        if name is not None:
            _check_name(conn, name, counter_id)
            conn.execute("UPDATE counters SET name = ? WHERE id = ?", (name, counter_id))
        if queue_ids is not None:
            _set_queues(conn, counter_id, queue_ids)
        if name is not None or queue_ids is not None:
            events.record(conn, "counter_updated", actor, counter_id=counter_id)
        if status is not None:
            changed = conn.execute(
                "UPDATE counters SET status = ? WHERE id = ? AND status != ?", (status, counter_id, status)
            ).rowcount
            if status == "closed":
                # The ticket keeps its tier, deadline and id, so it lands exactly where it was in line.
                for t in conn.execute(
                    "UPDATE tickets SET status = 'waiting', counter_id = NULL, called_at = NULL "
                    "WHERE counter_id = ? AND status = 'serving' RETURNING id, token_code, queue_id",
                    (counter_id,),
                ).fetchall():
                    events.record(conn, "returned", actor, t, counter_id=counter_id, detail="counter closed")
            if changed:
                events.record(conn, "counter_opened" if status == "open" else "counter_closed", actor,
                              counter_id=counter_id)
    return get_counter(conn, counter_id)


def delete_counter(conn: sqlite3.Connection, counter_id: int, actor: str = "system") -> int:
    """Delete a counter and its service history. Whoever it was serving goes back to their place in line."""
    with transaction(conn):
        c = get_counter(conn, counter_id)
        returned = conn.execute(
            "UPDATE tickets SET status = 'waiting', counter_id = NULL, called_at = NULL "
            "WHERE counter_id = ? AND status = 'serving'", (counter_id,)
        ).rowcount
        conn.execute("DELETE FROM counters WHERE id = ?", (counter_id,))
        events.record(conn, "counter_deleted", actor, detail=c["name"])
    return returned
