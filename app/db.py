"""SQLite access. Each edition has its own database (a file, or a hosted one), so bank and hospital data never mix."""
import os
import sqlite3
from contextlib import contextmanager

from app import config, remote

_ready: set[str] = set()
_tokens: dict[str, str] = {}  # hosted database address -> access token

# Migrations run in order; PRAGMA user_version records how many have been applied.
# Never edit a released entry: append a new one.
MIGRATIONS = [
    """
CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
INSERT INTO meta VALUES ('revision', '0');

CREATE TABLE queues (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL UNIQUE,
    prefix TEXT NOT NULL UNIQUE,
    description TEXT NOT NULL DEFAULT '',
    location TEXT NOT NULL DEFAULT '',
    bring TEXT NOT NULL DEFAULT '',
    accepting INTEGER NOT NULL DEFAULT 1 CHECK (accepting IN (0, 1)),
    default_service_seconds INTEGER NOT NULL DEFAULT 300 CHECK (default_service_seconds > 0),
    next_number INTEGER NOT NULL DEFAULT 1,
    number_day TEXT NOT NULL DEFAULT ''
);
CREATE TABLE counters (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL UNIQUE,
    status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'closed'))
);
CREATE TABLE counter_queues (
    counter_id INTEGER NOT NULL REFERENCES counters(id) ON DELETE CASCADE,
    queue_id INTEGER NOT NULL REFERENCES queues(id) ON DELETE CASCADE,
    PRIMARY KEY (counter_id, queue_id)
) WITHOUT ROWID;
CREATE TABLE tickets (
    id INTEGER PRIMARY KEY,
    public_key TEXT NOT NULL UNIQUE,
    client_key TEXT UNIQUE,
    token_code TEXT NOT NULL,
    business_day TEXT NOT NULL,
    queue_id INTEGER NOT NULL REFERENCES queues(id) ON DELETE CASCADE,
    name TEXT,
    customer_ref TEXT,
    note TEXT,
    red_flag INTEGER NOT NULL DEFAULT 0,
    priority TEXT NOT NULL,
    tier INTEGER NOT NULL DEFAULT 0,
    due_at INTEGER NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('waiting', 'serving', 'served', 'skipped', 'cancelled')),
    counter_id INTEGER REFERENCES counters(id) ON DELETE SET NULL,
    created_at INTEGER NOT NULL,
    queued_at INTEGER NOT NULL,
    called_at INTEGER,
    completed_at INTEGER,
    call_count INTEGER NOT NULL DEFAULT 0,
    delays INTEGER NOT NULL DEFAULT 0,
    CHECK ((status = 'serving') <= (counter_id IS NOT NULL AND called_at IS NOT NULL)),
    UNIQUE (token_code, business_day)
);
CREATE UNIQUE INDEX ux_active_customer ON tickets(queue_id, customer_ref)
    WHERE customer_ref IS NOT NULL AND status IN ('waiting', 'serving');
-- The database itself refuses to let one counter serve two people.
CREATE UNIQUE INDEX ux_one_per_counter ON tickets(counter_id) WHERE status = 'serving';
CREATE INDEX ix_tickets_order ON tickets(status, queue_id, tier DESC, due_at, id);
CREATE INDEX ix_tickets_created ON tickets(created_at);

CREATE TABLE service_log (
    id INTEGER PRIMARY KEY,
    ticket_id INTEGER NOT NULL REFERENCES tickets(id) ON DELETE CASCADE,
    queue_id INTEGER NOT NULL REFERENCES queues(id) ON DELETE CASCADE,
    counter_id INTEGER NOT NULL REFERENCES counters(id) ON DELETE CASCADE,
    priority TEXT NOT NULL,
    finished_at INTEGER NOT NULL,
    wait_seconds INTEGER NOT NULL,
    duration_seconds INTEGER NOT NULL,
    on_target INTEGER NOT NULL
);
CREATE INDEX ix_service_log ON service_log(counter_id, queue_id, id);
CREATE INDEX ix_service_log_time ON service_log(finished_at);

-- Append-only audit trail. No foreign keys: it must outlive whatever it describes.
CREATE TABLE events (
    id INTEGER PRIMARY KEY,
    at INTEGER NOT NULL,
    type TEXT NOT NULL,
    actor TEXT NOT NULL,
    ticket_id INTEGER,
    token TEXT,
    queue_id INTEGER,
    counter_id INTEGER,
    detail TEXT NOT NULL DEFAULT ''
);
CREATE INDEX ix_events_ticket ON events(ticket_id, id);
CREATE INDEX ix_events_counter ON events(counter_id, at);
CREATE TRIGGER events_no_update BEFORE UPDATE ON events BEGIN SELECT RAISE(ABORT, 'events are append-only'); END;

CREATE TABLE staff (
    id INTEGER PRIMARY KEY,
    username TEXT NOT NULL UNIQUE COLLATE NOCASE,
    display_name TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('agent', 'manager')),
    salt BLOB NOT NULL,
    passcode_hash BLOB NOT NULL,
    failed_logins INTEGER NOT NULL DEFAULT 0,
    locked_until INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE sessions (
    token_hash TEXT PRIMARY KEY,
    staff_id INTEGER NOT NULL REFERENCES staff(id) ON DELETE CASCADE,
    expires_at INTEGER NOT NULL
);
"""
    # Any change a screen could show bumps the revision, whichever process made it.
    + "".join(
        f"CREATE TRIGGER rev_{table}_{op.lower()} AFTER {op} ON {table} BEGIN "
        "UPDATE meta SET value = value + 1 WHERE key = 'revision'; END;\n"
        for table in ("tickets", "counters", "queues", "counter_queues")
        for op in ("INSERT", "UPDATE", "DELETE")
    ),
]


def path_for(site_key: str) -> str:
    if shared := config.shared_database(site_key):
        url, _tokens[url] = shared
        return url
    return os.path.join(config.data_dir(), f"{site_key}.db")


def connect(path: str) -> sqlite3.Connection | remote.Connection:
    if remote.is_remote(path):
        return remote.Connection(path, _tokens.get(path, ""))
    conn = sqlite3.connect(path, isolation_level=None, check_same_thread=False, timeout=5)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout=5000")
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def init_db(path: str) -> None:
    if not remote.is_remote(path):
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    conn = connect(path)
    try:
        migrate(conn)
    finally:
        conn.close()


def schema_version(conn: sqlite3.Connection) -> int:
    if isinstance(conn, sqlite3.Connection):
        return conn.execute("PRAGMA user_version").fetchone()[0]
    # Turso refuses PRAGMA user_version, so a hosted database keeps the number in a table.
    if conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'schema_version'").fetchone() is None:
        return 0
    return conn.execute("SELECT COALESCE(MAX(version), 0) FROM schema_version").fetchone()[0]


def _set_schema_version(conn: sqlite3.Connection, version: int) -> None:
    if isinstance(conn, sqlite3.Connection):
        conn.execute(f"PRAGMA user_version = {version}")
        return
    conn.execute("CREATE TABLE IF NOT EXISTS schema_version (version INTEGER PRIMARY KEY)")
    conn.execute("INSERT INTO schema_version VALUES (?)", (version,))


def migrate(conn: sqlite3.Connection) -> None:
    for version, script in enumerate(MIGRATIONS, start=1):
        if schema_version(conn) >= version:
            continue
        with transaction(conn):
            # Re-check under the write lock: another process may have just migrated.
            if schema_version(conn) < version:
                for statement in _statements(script):
                    conn.execute(statement)
                _set_schema_version(conn, version)


def _statements(script: str):
    """Split a script into statements (executescript would commit our transaction)."""
    buffer = ""
    for part in script.split(";"):
        buffer += part + ";"
        if sqlite3.complete_statement(buffer):
            if buffer.strip(" \n;"):
                yield buffer
            buffer = ""


@contextmanager
def transaction(conn: sqlite3.Connection):
    """Write transaction. IMMEDIATE takes the write lock up front, so reads inside it are safe to act on."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    else:
        conn.execute("COMMIT")


@contextmanager
def snapshot(conn: sqlite3.Connection):
    """Read transaction, so everything in one response describes the same instant."""
    conn.execute("BEGIN")
    try:
        yield conn
    finally:
        conn.execute("COMMIT")


def ensure_ready(site_key: str) -> str:
    """Create and prepare the database once per process; serverless hosts may never run the startup hook."""
    path = path_for(site_key)
    if path not in _ready:
        init_db(path)
        from app.services import bootstrap

        bootstrap.prepare(path, site_key)
        _ready.add(path)
    return path


def get_meta(conn: sqlite3.Connection, key: str, default: str = "") -> str:
    row = conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
    return row[0] if row else default


def set_meta(conn: sqlite3.Connection, key: str, value: str) -> None:
    conn.execute(
        "INSERT INTO meta VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value", (key, value)
    )
