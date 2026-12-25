"""The same rules must hold when every copy of the app shares one hosted database."""
import sqlite3
from concurrent.futures import ThreadPoolExecutor

import pytest

from app import db
from app.services import bootstrap, queues, staff, tickets
from app.sites import get_site
from tests.hosted import Hosted

SITE = get_site("bank")


@pytest.fixture
def server(tmp_path, monkeypatch):
    s = Hosted(tmp_path)
    monkeypatch.setenv("BANK_TURSO_DATABASE_URL", s.url("bank"))
    monkeypatch.setenv("BANK_TURSO_AUTH_TOKEN", s.TOKEN)
    yield s
    s.stop()


@pytest.fixture
def conn(server):
    c = db.connect(db.ensure_ready("bank"))
    yield c
    c.close()


def test_values_and_rows_survive_the_trip(conn):
    row = conn.execute("SELECT 1 AS one, 2.5 AS half, 'é' AS text, ? AS raw, NULL AS empty", (b"\x00\xff",)).fetchone()
    assert dict(row) == {"one": 1, "half": 2.5, "text": "é", "raw": b"\x00\xff", "empty": None}
    assert row[0] == row["one"] and tuple(row)[2] == "é"


def test_errors_and_rollback(conn):
    with pytest.raises(sqlite3.IntegrityError):
        with db.transaction(conn):
            conn.execute("INSERT INTO queues(name, prefix) VALUES ('A', 'A')")
            conn.execute("INSERT INTO queues(name, prefix) VALUES ('A', 'B')")
    assert conn.execute("SELECT COUNT(*) FROM queues").fetchone()[0] == 0
    with pytest.raises(sqlite3.OperationalError):
        conn.execute("SELECT * FROM nowhere")


def test_foreign_keys_are_enforced(conn):
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO counter_queues(counter_id, queue_id) VALUES (999, 999)")
    with pytest.raises(sqlite3.IntegrityError):
        with db.transaction(conn):
            conn.execute("INSERT INTO counter_queues(counter_id, queue_id) VALUES (999, 999)")


def test_many_people_at_once_get_different_numbers(server, conn):
    q = queues.create_queue(conn, "Loans", "L")

    def take(_):
        c = db.connect(server.url("bank"))
        try:
            return tickets.join(c, SITE, q["id"])
        finally:
            c.close()

    with ThreadPoolExecutor(8) as pool:
        made = list(pool.map(take, range(24)))
    assert sorted(t["token_code"] for t in made) == [f"L-{n:03d}" for n in range(1, 25)]
    assert all(tickets.get_by_key(conn, t["public_key"])["id"] == t["id"] for t in made)
    assert not server.streams, "every transaction must be closed"


def test_sample_day_is_sent_in_a_few_trips(server, conn):
    before = server.requests
    bootstrap.reset_demo(conn, SITE)
    assert server.requests - before < 25
    assert conn.execute("SELECT COUNT(*) FROM service_log").fetchone()[0] > 50
    assert conn.execute("SELECT COUNT(*) FROM tickets WHERE status = 'waiting'").fetchone()[0] > 5
    stored = sqlite3.connect(f"{server.folder}/bank-hosted.db")
    assert stored.execute("PRAGMA foreign_key_check").fetchall() == []
    stored.close()
    assert staff.list_all(conn), "staff accounts are kept"


def test_only_one_copy_runs_each_autopilot_beat(server, conn, fake_clock):
    other = db.connect(server.url("bank"))
    assert bootstrap.claim_beat(conn, 3) and not bootstrap.claim_beat(other, 3)
    fake_clock.advance(3)
    assert bootstrap.claim_beat(other, 3) and not bootstrap.claim_beat(conn, 3)


def test_refused_connection_is_a_database_error(server, monkeypatch):
    monkeypatch.setenv("BANK_TURSO_AUTH_TOKEN", "wrong")
    with pytest.raises(sqlite3.OperationalError, match="401"):
        db.connect(db.path_for("bank")).execute("SELECT 1")
