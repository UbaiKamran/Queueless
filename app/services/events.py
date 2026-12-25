"""Append-only audit trail. Written inside the same transaction as the change it records."""
import sqlite3

from app import clock


def record(conn: sqlite3.Connection, type_: str, actor: str, ticket: dict | sqlite3.Row | None = None,
           queue_id: int | None = None, counter_id: int | None = None, detail: str = "") -> None:
    conn.execute(
        "INSERT INTO events(at, type, actor, ticket_id, token, queue_id, counter_id, detail) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (
            clock.now(), type_, actor,
            ticket["id"] if ticket else None,
            ticket["token_code"] if ticket else None,
            queue_id if queue_id is not None or not ticket else ticket["queue_id"],
            counter_id, detail,
        ),
    )


def recent(conn: sqlite3.Connection, limit: int, before: int | None = None) -> list[dict]:
    rows = conn.execute(
        """
        SELECT e.id, e.at, e.type, e.actor, e.token, e.detail, q.name AS queue, c.name AS counter
        FROM events e LEFT JOIN queues q ON q.id = e.queue_id LEFT JOIN counters c ON c.id = e.counter_id
        WHERE :before IS NULL OR e.id < :before ORDER BY e.id DESC LIMIT :limit
        """,
        {"before": before, "limit": limit},
    )
    return [dict(r) for r in rows]


def staff_prioritised(conn: sqlite3.Connection, ticket_id: int) -> bool:
    return conn.execute(
        "SELECT 1 FROM events WHERE ticket_id = ? AND type = 'prioritised'", (ticket_id,)
    ).fetchone() is not None


def journey(conn: sqlite3.Connection, ticket_id: int) -> list[dict]:
    """Where a visit has been: one stop per department, for the person's own ticket page."""
    rows = conn.execute(
        """
        SELECT e.at, e.type, q.name AS queue, q.location, c.name AS counter
        FROM events e LEFT JOIN queues q ON q.id = e.queue_id LEFT JOIN counters c ON c.id = e.counter_id
        WHERE e.ticket_id = ? AND e.type IN ('joined', 'transferred', 'called') ORDER BY e.id
        """,
        (ticket_id,),
    )
    stops: list[dict] = []
    for r in rows:
        if r["type"] in ("joined", "transferred"):
            stops.append({"queue": r["queue"], "location": r["location"], "arrived_at": r["at"],
                          "called_at": None, "counter": None})
        elif stops:
            stops[-1].update(called_at=r["at"], counter=r["counter"])
    return stops
