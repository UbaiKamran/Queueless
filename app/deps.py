"""Request context: which edition, its database connection, and who is asking."""
import sqlite3
from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, Path, Request

from app import db
from app.errors import ApiError
from app.services import staff
from app.sites import Site, get_site


@dataclass
class Context:
    site: Site
    conn: sqlite3.Connection
    user: dict | None = None
    session: str | None = None

    @property
    def actor(self) -> str:
        return self.user["username"] if self.user else "self-service"


def cookie_name(site: Site) -> str:
    return f"queueless_{site.key}"


def get_context(request: Request, site: Annotated[str, Path(description="bank, hospital or campus")]):
    edition = get_site(site)
    conn = db.connect(db.ensure_ready(edition.key))
    try:
        scheme, _, bearer = request.headers.get("authorization", "").partition(" ")
        token = bearer if scheme.lower() == "bearer" else request.cookies.get(cookie_name(edition))
        yield Context(edition, conn, staff.from_session(conn, token), token)
    finally:
        conn.close()


Public = Annotated[Context, Depends(get_context)]


def require_staff(ctx: Public) -> Context:
    if ctx.user is None:
        raise ApiError(401, "login_required", "sign in to continue")
    return ctx


Staff = Annotated[Context, Depends(require_staff)]


def require_manager(ctx: Staff) -> Context:
    if ctx.user["role"] != "manager":
        raise ApiError(403, "manager_only", "only a manager can do this")
    return ctx


Manager = Annotated[Context, Depends(require_manager)]
