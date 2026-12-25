import asyncio
import os
import sqlite3

import pytest

from app import db
from app.live import stream
from tests.helpers import join, make_counter, make_queue


@pytest.mark.skipif(os.environ.get("QUEUELESS_TEST_HOSTED") == "1", reason="settings of a local file")
def test_pragmas(conn):
    assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1
    assert conn.execute("PRAGMA busy_timeout").fetchone()[0] == 5000


def test_migrations_run_once(db_path, conn):
    db.init_db(db_path)
    assert conn.execute("PRAGMA user_version").fetchone()[0] == len(db.MIGRATIONS)


def test_transaction_rolls_back(conn):
    with pytest.raises(sqlite3.IntegrityError):
        with db.transaction(conn):
            conn.execute("INSERT INTO queues(name, prefix) VALUES ('A', 'A')")
            conn.execute("INSERT INTO queues(name, prefix) VALUES ('A', 'B')")
    assert conn.execute("SELECT COUNT(*) FROM queues").fetchone()[0] == 0


def test_database_itself_refuses_two_people_at_one_counter(client, conn):
    q = make_queue(client)
    c = make_counter(client, "Desk 1", [q["id"]])
    join(client, q["id"])
    join(client, q["id"])
    client.post(f"/counters/{c['id']}/next")
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("UPDATE tickets SET status='serving', counter_id=?, called_at=1 WHERE token_code='A-002'", (c["id"],))


def test_audit_log_cannot_be_rewritten(client, conn):
    make_queue(client)
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("UPDATE events SET actor = 'someone else'")


def test_error_format(client):
    r = client.get("http://testserver/nope")
    assert (r.status_code, r.json()["error"]) == (404, "not_found")
    r = client.get("http://testserver/api/library/queues")
    assert (r.status_code, r.json()["error"]) == (404, "unknown_site")
    assert client.get("http://testserver/health").json() == {"status": "ok"}


@pytest.mark.parametrize("path", ["/", "/bank", "/hospital", "/bank/ticket/abc", "/bank/display", "/hospital/desk",
                                  "/hospital/manage", "/campus", "/campus/desk", "/docs"])
def test_pages_served_with_security_headers(client, path):
    r = client.get(f"http://testserver{path}")
    assert r.status_code == 200 and "{{" not in r.text
    assert r.headers["x-frame-options"] == "DENY" and r.headers["referrer-policy"] == "no-referrer"
    assert ("content-security-policy" in r.headers) == (path != "/docs")


def test_stream_reports_changes(client):
    async def scenario():
        messages = stream("bank", lifetime=10)
        assert (await anext(messages)).startswith("retry")
        first = await anext(messages)
        await asyncio.to_thread(make_queue, client)
        second = await asyncio.wait_for(anext(messages), 5)
        await messages.aclose()
        return first, second

    first, second = asyncio.run(scenario())
    assert first.startswith("event: change") and second.startswith("event: change") and first != second
