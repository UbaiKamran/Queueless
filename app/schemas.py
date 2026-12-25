from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator


def _text(low: int, high: int):
    return Annotated[str, StringConstraints(strip_whitespace=True, min_length=low, max_length=high)]


Name = _text(1, 100)
Short = _text(0, 200)
Status = Literal["waiting", "serving", "served", "skipped", "cancelled"]
Id = Annotated[int, Field(ge=1, le=2**53)]


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


# ---------- requests ----------

class QueueCreate(StrictModel):
    name: Name
    prefix: Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^[A-Za-z]{1,4}$")] = Field(
        description="1-4 letters A-Z; stored uppercase"
    )
    default_service_seconds: int = Field(300, ge=1, le=86_400)
    description: Short = ""
    location: Short = ""
    bring: Short = ""

    @field_validator("prefix")
    @classmethod
    def upper(cls, v: str) -> str:
        return v.upper()


class _Patch(StrictModel):
    @field_validator("*", mode="before")
    @classmethod
    def no_nulls(cls, v):
        if v is None:
            raise ValueError("leave the field out instead of sending null")
        return v


class QueuePatch(_Patch):
    name: Name | None = None
    default_service_seconds: int | None = Field(None, ge=1, le=86_400)
    description: Short | None = None
    location: Short | None = None
    bring: Short | None = None
    accepting: bool | None = None


def _dedupe(v: list[int] | None) -> list[int] | None:
    return None if v is None else list(dict.fromkeys(v))


class CounterCreate(StrictModel):
    name: Name
    queue_ids: list[Id] = Field(min_length=1, max_length=50)
    _dedupe = field_validator("queue_ids")(_dedupe)


class CounterPatch(_Patch):
    status: Literal["open", "closed"] | None = None
    name: Name | None = None
    queue_ids: list[Id] | None = Field(None, min_length=1, max_length=50)
    _dedupe = field_validator("queue_ids")(_dedupe)


class TicketCreate(StrictModel):
    name: Name | None = None
    customer_ref: Name | None = Field(None, description="Phone, account or patient number; stops double tickets")
    note: Short | None = None
    priority: str | None = Field(None, max_length=30, description="A priority code from GET /config")
    red_flag: bool = Field(False, description="Hospital only: danger signs reported at check-in")


class SoonerRequest(StrictModel):
    """One of the two: a self-service priority code, or a danger sign (hospital)."""
    priority: str | None = Field(None, max_length=30)
    red_flag: bool = False


class CounterAction(StrictModel):
    counter_id: Id


class TransferRequest(StrictModel):
    queue_id: Id
    counter_id: Id | None = Field(None, description="The counter serving the ticket; leave out for a waiting ticket")


class PriorityChange(StrictModel):
    priority: str = Field(max_length=30)


class LoginRequest(StrictModel):
    username: Name
    passcode: Annotated[str, StringConstraints(min_length=1, max_length=128)]


class StaffCreate(StrictModel):
    username: Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^[A-Za-z0-9._-]{2,40}$")]
    display_name: Name
    role: Literal["agent", "manager"] = "agent"
    passcode: Annotated[str, StringConstraints(min_length=8, max_length=128)]


class SiteRename(StrictModel):
    name: _text(1, 60)


class AutopilotSwitch(StrictModel):
    on: bool


# ---------- responses ----------

class QueueOut(BaseModel):
    id: int
    name: str
    prefix: str
    description: str
    location: str
    bring: str
    accepting: bool
    default_service_seconds: int


class Estimate(BaseModel):
    eta_seconds: int | None
    eta_low_seconds: int | None
    eta_high_seconds: int | None


class ServiceOut(QueueOut, Estimate):
    waiting: int
    covered: bool


class CounterOut(BaseModel):
    id: int
    name: str
    status: Literal["open", "closed"]
    queue_ids: list[int]
    serving_token: str | None = None


class TicketOut(Estimate):
    token: str
    key: str = Field(description="Secret for the holder's own ticket page")
    queue_id: int
    name: str | None
    customer_ref: str | None
    note: str | None
    red_flag: bool
    priority: str
    status: Status
    counter_id: int | None
    position: int | None
    ahead: int | None
    eta_reason: str | None
    created_at: int
    queued_at: int
    due_at: int
    called_at: int | None
    completed_at: int | None
    call_count: int
    delays_left: int


class Stop(BaseModel):
    queue: str | None
    location: str | None
    arrived_at: int
    called_at: int | None
    counter: str | None


class QueueBrief(BaseModel):
    id: int
    name: str
    prefix: str


class VisitorQueue(QueueBrief):
    location: str
    bring: str


class VisitorTicket(TicketOut):
    queue: VisitorQueue
    counter: str | None
    journey: list[Stop]
    can_ask_sooner: bool = Field(description="False once staff have set the priority, or it was already raised")
    restore_seconds: int
    server_time: int


class StatusServing(BaseModel):
    token: str
    counter_id: int
    since: int


class StatusWaiting(Estimate):
    token: str
    position: int
    priority: str


class StatusCounter(BaseModel):
    id: int
    name: str
    status: str
    serving_token: str | None


class QueueStatusOut(BaseModel):
    queue: QueueBrief
    open_counters: int
    eta_reason: str | None
    serving: list[StatusServing]
    waiting: list[StatusWaiting]
    counters: list[StatusCounter]
    counts: dict[Status, int]


class StaffOut(BaseModel):
    id: int
    username: str
    display_name: str
    role: str


class LoginOut(StaffOut):
    token: str = Field(description="Send as 'Authorization: Bearer <token>'; browsers get a cookie as well")
