"""Endpoints for signed-in staff working at a counter."""
from fastapi import APIRouter, Request, Response

from app import config
from app.deps import Public, Staff, cookie_name
from app.errors import ApiError
from app.schemas import (
    CounterAction, CounterOut, CounterPatch, LoginOut, LoginRequest, PriorityChange, StaffOut, TicketOut,
    TransferRequest,
)
from app.services import counters, staff, tickets, views

router = APIRouter(prefix="/api/{site}", tags=["staff"])


@router.post("/login", response_model=LoginOut, summary="Sign in. Five wrong passcodes lock the account for 5 minutes")
def login(body: LoginRequest, ctx: Public, request: Request, response: Response):
    token, user = staff.login(ctx.conn, body.username, body.passcode)
    https = request.url.scheme == "https" or request.headers.get("x-forwarded-proto") == "https"
    response.set_cookie(cookie_name(ctx.site), token, max_age=config.SESSION_SECONDS, httponly=True,
                        samesite="strict", secure=https, path=f"/api/{ctx.site.key}")
    return {**user, "token": token}


@router.post("/logout", status_code=204, summary="Sign out")
def logout(ctx: Public, response: Response):
    staff.logout(ctx.conn, ctx.session)
    response.delete_cookie(cookie_name(ctx.site), path=f"/api/{ctx.site.key}")


@router.get("/me", response_model=StaffOut, summary="Who is signed in")
def me(ctx: Staff):
    return ctx.user


@router.get("/counters", response_model=list[CounterOut], summary="All counters with status and current ticket")
def list_counters(ctx: Staff):
    return counters.list_counters(ctx.conn)


@router.patch("/counters/{counter_id}", response_model=CounterOut,
              summary="Open or close a counter (closing returns its ticket to the line). Managers may also edit it")
def patch_counter(counter_id: int, body: CounterPatch, ctx: Staff):
    if (body.name is not None or body.queue_ids is not None) and ctx.user["role"] != "manager":
        raise ApiError(403, "manager_only", "only a manager can change what a counter serves")
    return counters.update_counter(ctx.conn, counter_id, **body.model_dump(exclude_unset=True), actor=ctx.actor)


@router.get("/counters/{counter_id}/desk", summary="One counter's working screen: current ticket, line, no-shows")
def desk(counter_id: int, ctx: Staff):
    return views.desk(ctx.conn, counter_id)


@router.post("/counters/{counter_id}/next", response_model=TicketOut,
             summary="Call the next person: highest tier, then earliest deadline")
def call_next(counter_id: int, ctx: Staff):
    return views.ticket_view(ctx.conn, tickets.call_next(ctx.conn, counter_id, ctx.actor))


@router.get("/tickets/{token}", response_model=TicketOut, summary="Token details: status, position, estimate, counter")
def get_ticket(token: str, ctx: Staff):
    return views.ticket_view(ctx.conn, tickets.get_by_token(ctx.conn, token))


@router.post("/tickets/{token}/serve", response_model=TicketOut, summary="Mark served")
def serve(token: str, body: CounterAction, ctx: Staff):
    return views.ticket_view(ctx.conn, tickets.serve(ctx.conn, token, body.counter_id, ctx.actor))


@router.post("/tickets/{token}/skip", response_model=TicketOut, summary="Mark as a no-show")
def skip(token: str, body: CounterAction, ctx: Staff):
    return views.ticket_view(ctx.conn, tickets.skip(ctx.conn, token, body.counter_id, ctx.actor))


@router.post("/tickets/{token}/recall", response_model=TicketOut, summary="Announce the current ticket again")
def recall(token: str, body: CounterAction, ctx: Staff):
    return views.ticket_view(ctx.conn, tickets.recall(ctx.conn, token, body.counter_id, ctx.actor))


@router.post("/tickets/{token}/restore", response_model=TicketOut, summary="Bring back a no-show within 30 minutes")
def restore(token: str, ctx: Staff):
    return views.ticket_view(ctx.conn, tickets.restore(ctx.conn, token, ctx.actor))


@router.post("/tickets/{token}/transfer", response_model=TicketOut, summary="Send on to another service, same token")
def transfer(token: str, body: TransferRequest, ctx: Staff):
    t = tickets.transfer(ctx.conn, ctx.site, token, body.queue_id, body.counter_id, ctx.actor)
    return views.ticket_view(ctx.conn, t)


@router.post("/tickets/{token}/priority", response_model=TicketOut, summary="Change priority, or triage a patient")
def set_priority(token: str, body: PriorityChange, ctx: Staff):
    return views.ticket_view(ctx.conn, tickets.set_priority(ctx.conn, ctx.site, token, body.priority, ctx.actor))


@router.post("/tickets/{token}/cancel", response_model=TicketOut, summary="Cancel a waiting or serving ticket")
def cancel(token: str, ctx: Staff):
    t = tickets.get_by_token(ctx.conn, token)
    return views.ticket_view(ctx.conn, tickets.cancel(ctx.conn, t["id"], ctx.actor))
