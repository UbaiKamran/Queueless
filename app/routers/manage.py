"""Endpoints for managers: set-up, staff, figures and the activity log."""
from typing import Annotated

from fastapi import APIRouter, Query, Response

from app import config, db
from app.deps import Manager
from app.errors import ApiError
from app.schemas import (
    AutopilotSwitch, CounterCreate, CounterOut, QueueCreate, QueueOut, QueuePatch, SiteRename, StaffCreate, StaffOut,
)
from app.services import bootstrap, counters, events, insights, queues, staff, views

router = APIRouter(prefix="/api/{site}", tags=["managers"])
Hours = Annotated[int, Query(ge=1, le=168)]


@router.patch("/config", summary="Rename this branch or hospital")
def rename(body: SiteRename, ctx: Manager):
    db.set_meta(ctx.conn, "name", body.name)
    return views.site_config(ctx.conn, ctx.site)


@router.post("/queues", status_code=201, response_model=QueueOut, summary="Create a service queue")
def create_queue(body: QueueCreate, ctx: Manager):
    return queues.create_queue(ctx.conn, **body.model_dump(), actor=ctx.actor)


@router.patch("/queues/{queue_id}", response_model=QueueOut, summary="Edit a queue, or pause new tickets")
def patch_queue(queue_id: int, body: QueuePatch, ctx: Manager):
    return queues.update_queue(ctx.conn, queue_id, body.model_dump(exclude_unset=True), ctx.actor)


@router.delete("/queues/{queue_id}", summary="Delete a queue with all its tickets and history")
def delete_queue(queue_id: int, ctx: Manager):
    return {"deleted": True, "removed_customers": queues.delete_queue(ctx.conn, queue_id, ctx.actor)}


@router.post("/counters", status_code=201, response_model=CounterOut, summary="Create a counter for one or more queues")
def create_counter(body: CounterCreate, ctx: Manager):
    return counters.create_counter(ctx.conn, body.name, body.queue_ids, ctx.actor)


@router.delete("/counters/{counter_id}", summary="Delete a counter; whoever it was serving returns to the line")
def delete_counter(counter_id: int, ctx: Manager):
    return {"deleted": True, "returned_to_line": counters.delete_counter(ctx.conn, counter_id, ctx.actor)}


@router.get("/staff", response_model=list[StaffOut], summary="Staff accounts")
def list_staff(ctx: Manager):
    return staff.list_all(ctx.conn)


@router.post("/staff", status_code=201, response_model=StaffOut, summary="Add a staff account")
def add_staff(body: StaffCreate, ctx: Manager):
    return staff.create(ctx.conn, **body.model_dump(), actor=ctx.actor)


@router.delete("/staff/{staff_id}", status_code=204, summary="Remove a staff account and end its sessions")
def remove_staff(staff_id: int, ctx: Manager):
    staff.delete(ctx.conn, staff_id, ctx.user)


@router.get("/insights", summary="Live figures, tickets at risk, and which counter to open next")
def read_insights(ctx: Manager, hours: Hours = 8):
    return insights.overview(ctx.conn, hours)


@router.get("/insights/export.csv", summary="Completed services as CSV, without personal data", response_class=Response)
def export(ctx: Manager, hours: Hours = 24):
    return Response(insights.export_csv(ctx.conn, hours), media_type="text/csv; charset=utf-8", headers={
        "Content-Disposition": f'attachment; filename="queueless-{ctx.site.key}.csv"'})


@router.get("/events", summary="Activity log, newest first")
def read_events(ctx: Manager, limit: Annotated[int, Query(ge=1, le=200)] = 50, before: int | None = None):
    return events.recent(ctx.conn, limit, before)


def _demo_only() -> None:
    if not config.demo_mode():
        raise ApiError(404, "not_found", "demo tools are switched off")


@router.get("/demo", summary="Demo tools status")
def demo_status(ctx: Manager):
    return {"enabled": config.demo_mode(), "autopilot": bootstrap.autopilot_on(ctx.conn)}


@router.post("/demo/autopilot", summary="Demo: simulate arrivals and staff so the screens move")
def autopilot(body: AutopilotSwitch, ctx: Manager):
    _demo_only()
    bootstrap.set_autopilot(ctx.conn, body.on)
    return demo_status(ctx)


@router.post("/demo/reset", summary="Demo: replace all services, counters and tickets with a fresh sample day")
def reset(ctx: Manager):
    _demo_only()
    bootstrap.reset_demo(ctx.conn, ctx.site)
    return demo_status(ctx)
