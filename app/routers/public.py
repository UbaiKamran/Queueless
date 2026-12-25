"""Endpoints for visitors and waiting-room screens. No sign-in, and no personal data in list views."""
import io
from typing import Annotated

import segno
from fastapi import APIRouter, Header, Request, Response
from fastapi.responses import StreamingResponse

from app import config
from app.deps import Public
from app.live import stream
from app.schemas import QueueStatusOut, ServiceOut, SoonerRequest, TicketCreate, VisitorTicket
from app.services import tickets, views
from app.sites import get_site

router = APIRouter(prefix="/api/{site}", tags=["visitors"])


@router.get("/config", summary="Edition details: name, wording and priority classes")
def read_config(ctx: Public):
    return views.site_config(ctx.conn, ctx.site)


@router.get("/queues", response_model=list[ServiceOut], summary="Services with people waiting and the current wait")
def list_queues(ctx: Public):
    return views.services(ctx.conn, ctx.site)


@router.get("/queues/{queue_id}/status", response_model=QueueStatusOut,
            summary="Queue status: waiting tokens with positions and estimates, serving, counters, counts")
def queue_status(queue_id: int, ctx: Public):
    return views.queue_status(ctx.conn, queue_id)


@router.post("/queues/{queue_id}/tickets", status_code=201, response_model=VisitorTicket,
             summary="Take a ticket. Staff may set any priority; visitors only the self-service ones")
def join_queue(
    queue_id: int, ctx: Public, body: TicketCreate | None = None,
    idempotency_key: Annotated[str | None, Header(min_length=8, max_length=100)] = None,
):
    t = tickets.join(ctx.conn, ctx.site, queue_id, **(body or TicketCreate()).model_dump(),
                     client_key=idempotency_key, by_staff=ctx.user is not None, actor=ctx.actor)
    return views.visitor_view(ctx.conn, ctx.site, t)


@router.get("/track/{key}", response_model=VisitorTicket, summary="The holder's own ticket, live")
def track(key: str, ctx: Public):
    return views.visitor_view(ctx.conn, ctx.site, tickets.get_by_key(ctx.conn, key))


@router.post("/track/{key}/cancel", response_model=VisitorTicket, summary="Leave the queue")
def leave(key: str, ctx: Public):
    t = tickets.get_by_key(ctx.conn, key)
    return views.visitor_view(ctx.conn, ctx.site, tickets.cancel(ctx.conn, t["id"], "self-service"))


@router.post("/track/{key}/delay", response_model=VisitorTicket, summary="Ask for 10 more minutes (twice at most)")
def delay(key: str, ctx: Public):
    t = tickets.get_by_key(ctx.conn, key)
    return views.visitor_view(ctx.conn, ctx.site, tickets.delay(ctx.conn, t["id"]))


@router.post("/track/{key}/sooner", response_model=VisitorTicket,
             summary="Ask to be seen sooner, or report a danger sign. Staff can change it back")
def ask_sooner(key: str, body: SoonerRequest, ctx: Public):
    t = tickets.get_by_key(ctx.conn, key)
    t = tickets.ask_sooner(ctx.conn, ctx.site, t["id"], body.priority, body.red_flag)
    return views.visitor_view(ctx.conn, ctx.site, t)


@router.get("/track/{key}/qr.svg", summary="QR code that opens this ticket on a phone", response_class=Response)
def qr(key: str, ctx: Public, request: Request):
    t = tickets.get_by_key(ctx.conn, key)
    base = config.public_url() or str(request.base_url).rstrip("/")
    out = io.BytesIO()
    segno.make(f"{base}/{ctx.site.key}/ticket/{t['public_key']}", error="m").save(
        out, kind="svg", border=0, xmldecl=False, svgns=True, omitsize=True, dark="#14201c"
    )
    return Response(out.getvalue(), media_type="image/svg+xml")


@router.get("/board", summary="Waiting-room screen: who is called where, and who is next")
def board(ctx: Public):
    return views.board(ctx.conn, ctx.site)


@router.get("/stream", summary="Server-sent events: a message each time anything on the floor changes",
            response_class=StreamingResponse)
async def live(site: str):
    get_site(site)
    return StreamingResponse(stream(site), media_type="text/event-stream",
                             headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})
