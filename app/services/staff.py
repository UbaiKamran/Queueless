"""Staff accounts and sessions. Passcodes are salted scrypt hashes; only a hash of each session is stored."""
import hashlib
import hmac
import secrets
import sqlite3

from app import clock, config
from app.db import transaction
from app.errors import ApiError
from app.services import events

_BAD_LOGIN = "that username and passcode do not match"


def _hash(passcode: str, salt: bytes) -> bytes:
    return hashlib.scrypt(passcode.encode(), salt=salt, n=2**14, r=8, p=1)


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _out(row: sqlite3.Row) -> dict:
    return {k: row[k] for k in ("id", "username", "display_name", "role")}


def create(conn: sqlite3.Connection, username: str, display_name: str, role: str, passcode: str,
           actor: str = "system") -> dict:
    salt = secrets.token_bytes(16)
    hashed = _hash(passcode, salt)
    with transaction(conn):
        if conn.execute("SELECT 1 FROM staff WHERE username = ?", (username,)).fetchone():
            raise ApiError(409, "duplicate_username", "that username is already taken")
        row = conn.execute(
            "INSERT INTO staff(username, display_name, role, salt, passcode_hash) VALUES (?, ?, ?, ?, ?) RETURNING *",
            (username, display_name, role, salt, hashed),
        ).fetchone()
        events.record(conn, "staff_added", actor, detail=f"{username} ({role})")
    return _out(row)


def list_all(conn: sqlite3.Connection) -> list[dict]:
    return [_out(r) for r in conn.execute("SELECT * FROM staff ORDER BY role DESC, username")]


def delete(conn: sqlite3.Connection, staff_id: int, actor: dict) -> None:
    with transaction(conn):
        row = conn.execute("SELECT * FROM staff WHERE id = ?", (staff_id,)).fetchone()
        if row is None:
            raise ApiError(404, "staff_not_found", f"staff member {staff_id} does not exist")
        if staff_id == actor["id"]:
            raise ApiError(409, "own_account", "you cannot remove your own account")
        conn.execute("DELETE FROM staff WHERE id = ?", (staff_id,))
        events.record(conn, "staff_removed", actor["username"], detail=row["username"])


def login(conn: sqlite3.Connection, username: str, passcode: str) -> tuple[str, dict]:
    now = clock.now()
    row = conn.execute("SELECT * FROM staff WHERE username = ?", (username,)).fetchone()
    if row is None:
        _hash(passcode, b"0" * 16)  # same work as a real check, so timing does not reveal usernames
        raise ApiError(401, "bad_login", _BAD_LOGIN)
    if row["locked_until"] > now:
        raise ApiError(429, "locked_out", "too many wrong passcodes; try again in a few minutes")
    correct = hmac.compare_digest(_hash(passcode, row["salt"]), row["passcode_hash"])
    with transaction(conn):
        if not correct:
            failed = conn.execute(
                "UPDATE staff SET failed_logins = failed_logins + 1 WHERE id = ? RETURNING failed_logins", (row["id"],)
            ).fetchone()
            if failed and failed[0] >= config.MAX_FAILED_LOGINS:
                conn.execute("UPDATE staff SET failed_logins = 0, locked_until = ? WHERE id = ?",
                             (now + config.LOCKOUT_SECONDS, row["id"]))
                events.record(conn, "account_locked", "system", detail=row["username"])
        else:
            token = secrets.token_urlsafe(32)
            conn.execute("UPDATE staff SET failed_logins = 0 WHERE id = ?", (row["id"],))
            conn.execute("DELETE FROM sessions WHERE expires_at < ?", (now,))
            conn.execute("INSERT INTO sessions VALUES (?, ?, ?)",
                         (_digest(token), row["id"], now + config.SESSION_SECONDS))
    if not correct:
        raise ApiError(401, "bad_login", _BAD_LOGIN)
    return token, _out(row)


def from_session(conn: sqlite3.Connection, token: str | None) -> dict | None:
    if not token:
        return None
    row = conn.execute(
        "SELECT s.* FROM sessions x JOIN staff s ON s.id = x.staff_id WHERE x.token_hash = ? AND x.expires_at > ?",
        (_digest(token), clock.now()),
    ).fetchone()
    return _out(row) if row else None


def logout(conn: sqlite3.Connection, token: str | None) -> None:
    if token:
        conn.execute("DELETE FROM sessions WHERE token_hash = ?", (_digest(token),))
