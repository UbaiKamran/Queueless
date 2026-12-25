"""Live updates over server-sent events.

Database triggers bump a revision on every visible change, so this works no matter which process
made it. Clients get the revision number and refetch the view they show. One cached lookup is shared
by every screen connected to this process.
"""
import asyncio
import os
import time

from app import db

POLL_SECONDS = 1.0 if os.environ.get("VERCEL") else 0.4  # a hosted database is asked less often
HEARTBEAT_SECONDS = 15
# Browsers reconnect by themselves; ending streams now and then frees dead connections.
LIFETIME_SECONDS = 240

_cache: dict[str, tuple[float, str]] = {}


def _read_revision(site_key: str) -> str:
    conn = db.connect(db.ensure_ready(site_key))
    try:
        return db.get_meta(conn, "revision", "0")
    finally:
        conn.close()


async def revision(site_key: str) -> str:
    checked, value = _cache.get(site_key, (0.0, ""))
    if time.monotonic() - checked >= POLL_SECONDS:
        # Claim the slot first so concurrent clients reuse the old value instead of all querying.
        _cache[site_key] = (time.monotonic(), value)
        value = await asyncio.to_thread(_read_revision, site_key)
        _cache[site_key] = (time.monotonic(), value)
    return value


async def stream(site_key: str, lifetime: float = LIFETIME_SECONDS):
    started = last_sent = time.monotonic()
    seen = None
    yield "retry: 1000\n\n"
    while time.monotonic() - started < lifetime:
        current = await revision(site_key)
        if current and current != seen:
            seen, last_sent = current, time.monotonic()
            yield f"event: change\ndata: {current}\n\n"
        elif time.monotonic() - last_sent > HEARTBEAT_SECONDS:
            last_sent = time.monotonic()
            yield ": still here\n\n"
        await asyncio.sleep(POLL_SECONDS)
