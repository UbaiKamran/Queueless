import asyncio
import contextlib
import logging
import random
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from app import config, db
from app.errors import install_handlers
from app.routers import desk, manage, pages, public
from app.services import bootstrap
from app.sites import SITES, get_site

log = logging.getLogger("queueless")
BEAT_SECONDS = 3

SECURITY_HEADERS = {
    b"x-content-type-options": b"nosniff",
    b"x-frame-options": b"DENY",
    b"referrer-policy": b"no-referrer",  # ticket links are secrets; never leak them
}
CSP = (b"default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; "
       b"frame-ancestors 'none'; base-uri 'none'; form-action 'self'")


class SecurityHeaders:
    """Plain ASGI middleware, so event streams are not buffered."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        async def add_headers(message):
            if message["type"] == "http.response.start":
                headers = dict(SECURITY_HEADERS)
                if not scope["path"].startswith(("/docs", "/redoc")):  # Swagger loads from a CDN
                    headers[b"content-security-policy"] = CSP
                if scope["path"].startswith("/api/"):
                    headers[b"cache-control"] = b"no-store"
                else:
                    headers[b"cache-control"] = b"no-cache"
                present = {k.lower() for k, _ in message["headers"]}
                message["headers"] = [*message["headers"], *((k, v) for k, v in headers.items() if k not in present)]
            await send(message)

        await self.app(scope, receive, add_headers if scope["type"] == "http" else send)


def _autopilot_beat(site_key: str, rng: random.Random) -> None:
    conn = db.connect(db.ensure_ready(site_key))
    try:
        if bootstrap.autopilot_on(conn) and bootstrap.claim_beat(conn, BEAT_SECONDS):
            bootstrap.autopilot_step(conn, get_site(site_key), rng)
    finally:
        conn.close()


async def _autopilot() -> None:
    rng = random.Random()
    while True:
        await asyncio.sleep(BEAT_SECONDS)
        for site_key in SITES:
            try:
                await asyncio.to_thread(_autopilot_beat, site_key, rng)
            except Exception:
                log.exception("autopilot step failed")


@asynccontextmanager
async def lifespan(_: FastAPI):
    for site_key in SITES:
        await asyncio.to_thread(db.ensure_ready, site_key)
    task = asyncio.create_task(_autopilot()) if config.demo_mode() else None
    yield
    if task:
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task


app = FastAPI(
    title="QueueLess",
    description=(
        "Queue management for banks, hospitals and universities. Use `bank`, `hospital` or `campus` for `{site}`: each edition has its own "
        "database, staff and priority rules. Staff endpoints need a session from `POST /api/{site}/login`."
    ),
    version="2.0.0",
    lifespan=lifespan,
)
install_handlers(app)
app.add_middleware(SecurityHeaders)
app.include_router(public.router)
app.include_router(desk.router)
app.include_router(manage.router)


@app.get("/health", summary="Health check: every database answers", tags=["meta"])
def health():
    for site_key in SITES:
        conn = db.connect(db.ensure_ready(site_key))
        try:
            conn.execute("SELECT 1 FROM meta").fetchone()
        finally:
            conn.close()
    return {"status": "ok"}


app.include_router(pages.router)
app.mount("/static", StaticFiles(directory=pages.STATIC), name="static")
