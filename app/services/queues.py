import sqlite3

from app.db import transaction
from app.errors import ApiError
from app.services import events

FIELDS = "id, name, prefix, description, location, bring, accepting, default_service_seconds"


def _out(row: sqlite3.Row) -> dict:
    return {**dict(row), "accepting": bool(row["accepting"])}


def _check_unique(conn: sqlite3.Connection, name: str | None, prefix: str | None, own_id: int = 0) -> None:
    dup = conn.execute(
        "SELECT name, prefix FROM queues WHERE id != ? AND (name = ? OR prefix = ?)", (own_id, name, prefix)
    ).fetchone()
    if dup:
        field = "name" if dup["name"] == name else "prefix"
        raise ApiError(409, f"duplicate_queue_{field}", f"a queue with this {field} already exists")


def create_queue(conn: sqlite3.Connection, name: str, prefix: str, default_service_seconds: int = 300,
                 description: str = "", location: str = "", bring: str = "", actor: str = "system") -> dict:
    with transaction(conn):
        _check_unique(conn, name, prefix)
        cur = conn.execute(
            "INSERT INTO queues(name, prefix, default_service_seconds, description, location, bring) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (name, prefix, default_service_seconds, description, location, bring),
        )
        events.record(conn, "queue_created", actor, queue_id=cur.lastrowid, detail=name)
    return get_queue(conn, cur.lastrowid)


def get_queue(conn: sqlite3.Connection, queue_id: int) -> dict:
    row = conn.execute(f"SELECT {FIELDS} FROM queues WHERE id = ?", (queue_id,)).fetchone()
    if row is None:
        raise ApiError(404, "queue_not_found", f"queue {queue_id} does not exist")
    return _out(row)


def list_queues(conn: sqlite3.Connection) -> list[dict]:
    return [_out(r) for r in conn.execute(f"SELECT {FIELDS} FROM queues ORDER BY id")]


def update_queue(conn: sqlite3.Connection, queue_id: int, changes: dict, actor: str) -> dict:
    """`changes` keys come from the QueuePatch schema, never from raw input."""
    with transaction(conn):
        get_queue(conn, queue_id)
        _check_unique(conn, changes.get("name"), None, queue_id)
        if changes:
            conn.execute(
                f"UPDATE queues SET {', '.join(f'{k} = :{k}' for k in changes)} WHERE id = :id",
                {**changes, "id": queue_id},
            )
            events.record(conn, "queue_updated", actor, queue_id=queue_id, detail=", ".join(sorted(changes)))
    return get_queue(conn, queue_id)


def delete_queue(conn: sqlite3.Connection, queue_id: int, actor: str = "system") -> int:
    """Delete a queue with all its tickets (history too). Returns how many waiting/serving people were removed."""
    with transaction(conn):
        q = get_queue(conn, queue_id)
        (removed,) = conn.execute(
            "SELECT COUNT(*) FROM tickets WHERE queue_id = ? AND status IN ('waiting', 'serving')", (queue_id,)
        ).fetchone()
        conn.execute("DELETE FROM queues WHERE id = ?", (queue_id,))
        events.record(conn, "queue_deleted", actor, detail=f"{q['name']}, {removed} active tickets removed")
    return removed
