"""A small sqlite3-style connection to a hosted SQLite database (Turso / libSQL) over HTTP.

Hosts like Vercel run many copies of the app and keep no files, so every copy must share one database.
This offers just what the services use (execute, rows, rowcount, lastrowid) and raises the same sqlite3
errors, so the SQL and the locking rules are identical in both places.

Protocol: https://github.com/tursodatabase/libsql/blob/main/docs/HRANA_3_SPEC.md
"""
import base64
import http.client
import json
import random
import sqlite3
import threading
import time
from urllib.parse import urlsplit

BUSY_SECONDS = 10  # longer than the busy_timeout of a local file, because each step crosses the network
IDLE_SECONDS = 8  # older idle sockets may have been closed by the other side
TIMEOUT_SECONDS = 20

_idle: dict[str, list[tuple[float, http.client.HTTPConnection]]] = {}
_lock = threading.Lock()


def is_remote(path: str) -> bool:
    return path.startswith(("libsql://", "https://", "http://"))


class Row:
    """Like sqlite3.Row: works by position, by column name, and with dict()."""

    __slots__ = ("_names", "_values")

    def __init__(self, names: dict[str, int], values: list):
        self._names, self._values = names, values

    def __getitem__(self, key):
        return self._values[self._names[key] if isinstance(key, str) else key]

    def __iter__(self):
        return iter(self._values)

    def __len__(self):
        return len(self._values)

    def keys(self):
        return list(self._names)


class Cursor:
    def __init__(self, result: dict, reads: bool):
        names = {c["name"]: i for i, c in enumerate(result["cols"])}
        self._rows = iter([Row(names, [_decode(v) for v in r]) for r in result["rows"]])
        self.rowcount = -1 if reads else result["affected_row_count"]
        self.lastrowid = int(result["last_insert_rowid"] or 0)

    def __iter__(self):
        return self._rows

    def fetchone(self):
        return next(self._rows, None)

    def fetchall(self):
        return list(self._rows)


def _encode(value) -> dict:
    if value is None:
        return {"type": "null"}
    if isinstance(value, int):  # bool too
        return {"type": "integer", "value": str(int(value))}
    if isinstance(value, float):
        return {"type": "float", "value": value}
    if isinstance(value, str):
        return {"type": "text", "value": value}
    if isinstance(value, (bytes, bytearray, memoryview)):
        return {"type": "blob", "base64": base64.b64encode(value).decode()}
    raise sqlite3.InterfaceError(f"cannot store a {type(value).__name__}")


def _decode(v: dict):
    kind = v["type"]
    if kind == "integer":
        return int(v["value"])
    if kind == "blob":
        data = v["base64"]
        return base64.b64decode(data + "=" * (-len(data) % 4))
    return None if kind == "null" else v["value"]


def _statement(sql: str, args=()) -> dict:
    stmt = {"sql": sql, "want_rows": True}
    if isinstance(args, dict):
        stmt["named_args"] = [{"name": k, "value": _encode(v)} for k, v in args.items()]
    elif args:
        stmt["args"] = [_encode(v) for v in args]
    return {"type": "execute", "stmt": stmt}


def _error(e: dict) -> sqlite3.Error:
    message, code = e.get("message") or "database error", e.get("code") or ""
    if "CONSTRAINT" in code or "constraint failed" in message:
        return sqlite3.IntegrityError(message)
    if "BUSY" in code:
        return sqlite3.OperationalError(f"database is locked: {message}")
    return sqlite3.OperationalError(message)


FOREIGN_KEYS = _statement("PRAGMA foreign_keys=ON")
CLOSE = {"type": "close"}


class Connection:
    def __init__(self, url: str, token: str = ""):
        self._home = url.replace("libsql://", "https://", 1).rstrip("/")
        self._base, self._token = self._home, token
        self._baton = None  # set while a transaction is open on the server

    # ---- the sqlite3 calls the services use ----
    def execute(self, sql: str, args=()) -> Cursor:
        verb = sql.split(None, 1)[0].upper()
        if verb == "BEGIN":
            return self._begin(sql)
        if verb in ("COMMIT", "ROLLBACK"):
            return self._end(sql, verb)
        reads = verb == "SELECT"
        stmt = _statement(sql, args)
        if self._baton:
            return Cursor(self._send([stmt])[-1], reads)
        steps = [stmt, CLOSE] if reads else [FOREIGN_KEYS, stmt, CLOSE]
        return Cursor(self._send(steps, repeatable=reads)[-2], reads)

    def executemany(self, sql: str, rows) -> None:
        """All rows in one round trip. Outside a transaction each row commits by itself, as in sqlite3."""
        steps = [_statement(sql, r) for r in rows]
        if steps:
            self._send(steps if self._baton else [FOREIGN_KEYS, *steps, CLOSE])

    def close(self) -> None:
        if self._baton:
            self._end("ROLLBACK", "ROLLBACK")

    # ---- transactions ----
    def _begin(self, sql: str) -> Cursor:
        if self._baton:
            raise sqlite3.OperationalError("cannot start a transaction within a transaction")
        give_up = time.monotonic() + BUSY_SECONDS
        pause = 0.02
        while True:
            try:
                return Cursor(self._send([FOREIGN_KEYS, _statement(sql)], repeatable=True)[-1], False)
            except sqlite3.OperationalError as e:
                self._abandon()
                if "locked" not in str(e) or time.monotonic() + pause > give_up:
                    raise
            # Short, uneven waits: with long regular ones, someone in a crowd can keep missing their turn.
            time.sleep(pause * random.uniform(0.5, 1.5))
            pause = min(pause * 1.5, 0.12)

    def _end(self, sql: str, verb: str) -> Cursor | None:
        if not self._baton:
            if verb == "ROLLBACK":
                return None  # the server already dropped the transaction
            raise sqlite3.OperationalError("the transaction was lost before it could be saved")
        try:
            return Cursor(self._send([_statement(sql), CLOSE])[0], False)
        except sqlite3.Error:
            if verb == "COMMIT":
                raise
            return None  # nothing was saved, and the caller is about to see the real error
        finally:
            self._baton, self._base = None, self._home

    def _abandon(self) -> None:
        if self._baton:
            try:
                self._send([CLOSE])
            except sqlite3.Error:
                pass
        self._baton, self._base = None, self._home

    # ---- HTTP ----
    def _send(self, steps: list[dict], repeatable: bool = False) -> list[dict]:
        body = json.dumps({"baton": self._baton, "requests": steps}).encode()
        status, raw = self._post(body, repeatable)
        if status != 200:
            self._baton, self._base = None, self._home
            raise sqlite3.OperationalError(f"database answered {status}: {raw[:200].decode(errors='replace')}")
        reply = json.loads(raw)
        self._baton = reply.get("baton")
        self._base = (reply.get("base_url") or self._base).rstrip("/")
        out = []
        for r in reply["results"]:
            if r["type"] == "error":
                raise _error(r["error"])
            out.append(r["response"].get("result") or {})
        return out

    def _post(self, body: bytes, repeatable: bool) -> tuple[int, bytes]:
        url = urlsplit(self._base)
        origin = f"{url.scheme}://{url.netloc}"
        headers = {"Content-Type": "application/json"}
        if self._token:
            headers["Authorization"] = f"Bearer {self._token}"
        for attempt in (1, 2):
            http_conn = _take(origin) if attempt == 1 else None
            if http_conn is None:
                kind = http.client.HTTPSConnection if url.scheme == "https" else http.client.HTTPConnection
                http_conn = kind(url.netloc, timeout=TIMEOUT_SECONDS)
            try:
                http_conn.request("POST", f"{url.path}/v2/pipeline", body, headers)
                response = http_conn.getresponse()
                raw = response.read()
            except (OSError, http.client.HTTPException) as e:
                http_conn.close()
                # Repeat only what cannot apply twice: reads, and opening a transaction.
                if attempt == 1 and repeatable and self._baton is None:
                    continue
                self._baton, self._base = None, self._home
                raise sqlite3.OperationalError(f"database unreachable: {type(e).__name__}") from e
            if response.will_close:
                http_conn.close()
            else:
                with _lock:
                    _idle.setdefault(origin, []).append((time.time(), http_conn))
            return response.status, raw
        raise AssertionError("unreachable")


def _take(origin: str) -> http.client.HTTPConnection | None:
    """The most recently used open socket, so a request does not pay for a new TLS handshake."""
    with _lock:
        pool = _idle.get(origin, [])
        while pool:
            used, http_conn = pool.pop()
            if time.time() - used < IDLE_SECONDS:
                return http_conn
            http_conn.close()
    return None
