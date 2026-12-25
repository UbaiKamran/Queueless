"""Walk through every edition against a running server (demo mode): python demo.py [http://127.0.0.1:8000]

Uses the sample data, adds a few tickets of its own and removes what it can at the end.
"""
import sys

import httpx

BASE = sys.argv[1].rstrip("/") if len(sys.argv) > 1 else "http://127.0.0.1:8000"


def edition(key: str) -> tuple[httpx.Client, httpx.Client]:
    visitor = httpx.Client(base_url=f"{BASE}/api/{key}", timeout=15)
    manager = httpx.Client(base_url=f"{BASE}/api/{key}", timeout=15)
    ok(manager.post("/login", json={"username": "manager", "passcode": "demo-1234"}))
    return visitor, manager


def ok(r: httpx.Response) -> dict:
    if r.is_error:
        sys.exit(f"{r.request.method} {r.request.url.path} failed: {r.text}")
    return r.json()


def say(title: str) -> None:
    print(f"\n{title}\n{'-' * len(title)}")


def show(t: dict) -> str:
    wait = "no estimate" if t["eta_seconds"] is None else f"about {round(t['eta_seconds'] / 60)} min"
    where = f"position {t['position']}, {wait}" if t["status"] == "waiting" else t["status"]
    return f"{t['token']}  {t['priority']:<9} {where}"


def bank() -> None:
    visitor, manager = edition("bank")
    say("BANK: join, fair order, and no queue-jumping")
    q = {x["prefix"]: x for x in ok(visitor.get("/queues"))}
    a = ok(visitor.post(f"/queues/{q['C']['id']}/tickets", json={"name": "Walkthrough one"}))
    b = ok(visitor.post(f"/queues/{q['C']['id']}/tickets", json={"name": "Walkthrough two", "priority": "assisted"}))
    print(show(a), "\n" + show(b), " <- assisted customers get a 5 minute target, so they move up")
    r = visitor.post(f"/queues/{q['C']['id']}/tickets", json={"priority": "premier"})
    print(f"Choosing 'premier' yourself: {r.status_code} {r.json()['error']}")

    say("BANK: what should the manager do?")
    tip = ok(manager.get("/insights"))["recommendation"]
    print(f"Open {tip['counter']}: saves {tip['average_saved_seconds'] // 60} min per person on average" if tip else "Nothing to change")
    for t in (a, b):
        ok(visitor.post(f"/track/{t['key']}/cancel"))


def hospital() -> None:
    visitor, manager = edition("hospital")
    q = {x["prefix"]: x for x in ok(visitor.get("/queues"))}
    say("HOSPITAL: a danger sign at check-in")
    t = ok(visitor.post(f"/queues/{q['L']['id']}/tickets", json={}))
    print(show(t), " <- one tap, no questions")
    t = ok(visitor.post(f"/track/{t['key']}/sooner", json={"red_flag": True}))
    print(show(t), " <- moved up at once, flagged for staff")
    t = ok(manager.post(f"/tickets/{t['token']}/priority", json={"priority": "level1"}))
    print(show(t), " <- a nurse triages to level 1")

    say("HOSPITAL: one ticket, two departments")
    lab = ok(manager.post("/counters", json={"name": "Walkthrough lab", "queue_ids": [q["L"]["id"]]}))
    ok(manager.post(f"/counters/{lab['id']}/next"))
    print(show(ok(visitor.get(f"/track/{t['key']}"))), "at Walkthrough lab")
    r = manager.post(f"/counters/{lab['id']}/next")
    print(f"Calling another while busy: {r.status_code} {r.json()['error']}")
    ok(manager.post(f"/tickets/{t['token']}/transfer", json={"queue_id": q["P"]["id"], "counter_id": lab["id"]}))
    view = ok(visitor.get(f"/track/{t['key']}"))
    print(show(view), "| visit so far:", " > ".join(s["queue"] for s in view["journey"]))
    ok(manager.delete(f"/counters/{lab['id']}"))
    ok(visitor.post(f"/track/{t['key']}/cancel"))
    r = visitor.post(f"/track/{t['key']}/cancel")
    print(f"Cancelling twice: {r.status_code} {r.json()['error']}")


def campus() -> None:
    visitor, manager = edition("campus")
    say("CAMPUS: a deadline today, with staff having the last word")
    q = {x["prefix"]: x for x in ok(visitor.get("/queues"))}
    print(f"{q['F']['name']}, bring: {q['F']['bring']}")
    t = ok(visitor.post(f"/queues/{q['F']['id']}/tickets"))
    print(show(t))
    t = ok(visitor.post(f"/track/{t['key']}/sooner", json={"priority": "deadline"}))
    print(show(t), " <- second tap: my deadline is today")
    ok(manager.post(f"/tickets/{t['token']}/priority", json={"priority": "standard"}))
    r = visitor.post(f"/track/{t['key']}/sooner", json={"priority": "deadline"})
    print(f"Asking again after staff said no: {r.status_code} {r.json()['error']}")
    ok(visitor.post(f"/track/{t['key']}/cancel"))


if __name__ == "__main__":
    try:
        bank()
        hospital()
        campus()
    except httpx.ConnectError:
        sys.exit(f"No server at {BASE}. Start it first: python -m app")
    print("\nDone.")
