"""A stand-in for a hosted libSQL server: the same HTTP protocol, backed by local SQLite files."""
import base64
import itertools
import json
import os
import sqlite3
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


def _in(v):
    kind = v["type"]
    if kind == "blob":
        return base64.b64decode(v["base64"])
    return None if kind == "null" else int(v["value"]) if kind == "integer" else v["value"]


def _out(v):
    if v is None:
        return {"type": "null"}
    if isinstance(v, bytes):
        return {"type": "blob", "base64": base64.b64encode(v).decode().rstrip("=")}
    if isinstance(v, int):
        return {"type": "integer", "value": str(v)}
    return {"type": "float" if isinstance(v, float) else "text", "value": v}


class Hosted:
    TOKEN = "test-token"

    def __init__(self, folder):
        self.folder, self.streams, self.ids, self.requests = str(folder), {}, itertools.count(1), 0
        self.seen: set[str] = set()
        outer = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"
            disable_nagle_algorithm = True

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                allowed = self.headers.get("Authorization") == f"Bearer {outer.TOKEN}"
                status, reply = outer.answer(self.path, body) if allowed else (401, {"error": "bad token"})
                raw = json.dumps(reply).encode()
                self.send_response(status)
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def log_message(self, *_):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.server.block_on_close = False
        threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()

    def url(self, name: str) -> str:
        return f"http://127.0.0.1:{self.server.server_port}/{name}"

    def stop(self):
        self.server.shutdown()
        self.server.server_close()
        for conn in self.streams.values():
            conn.close()

    def answer(self, path: str, body: dict):
        self.requests += 1
        baton = body.get("baton")
        if baton:
            conn = self.streams.pop(baton, None)
            if conn is None:
                return 400, {"error": "unknown stream"}
        else:
            file = os.path.join(self.folder, path.split("/")[1] + "-hosted.db")
            conn = sqlite3.connect(file, isolation_level=None, check_same_thread=False, timeout=0.2)
            if file not in self.seen:
                conn.execute("PRAGMA journal_mode=WAL")
                self.seen.add(file)
            conn.execute("PRAGMA synchronous=OFF")  # test data; no need to survive a power cut
        results, is_open = [], True
        for step in body["requests"]:
            if step["type"] == "close":
                conn.close()
                is_open = False
                results.append({"type": "ok", "response": {"type": "close"}})
                continue
            stmt = step["stmt"]
            args = ({a["name"]: _in(a["value"]) for a in stmt["named_args"]} if "named_args" in stmt
                    else [_in(a) for a in stmt.get("args", [])])
            words = stmt["sql"].split()
            # Turso refuses pragmas such as user_version. foreign_key_check is only used by the tests.
            if words[0].upper() == "PRAGMA" and not words[1].startswith(("foreign_keys", "foreign_key_check")):
                results.append({"type": "error", "error": {
                    "message": f"SQL not allowed statement: {stmt['sql']}", "code": "SQL_PARSE_ERROR"}})
                continue
            try:
                cur = conn.execute(stmt["sql"], args)
                rows = [[_out(v) for v in r] for r in cur.fetchall()]
                results.append({"type": "ok", "response": {"type": "execute", "result": {
                    "cols": [{"name": c[0]} for c in cur.description or []], "rows": rows,
                    "affected_row_count": max(cur.rowcount, 0), "last_insert_rowid": str(cur.lastrowid or 0)}}})
            except sqlite3.Error as e:
                results.append({"type": "error", "error": {"message": str(e), "code": e.sqlite_errorname}})
        key = f"stream-{next(self.ids)}" if is_open else None
        if key:
            self.streams[key] = conn
        return 200, {"baton": key, "base_url": None, "results": results}
