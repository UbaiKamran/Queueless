"""Fair ordering, triage, transfers, recalls and the figures built on them."""
import threading

from app import db
from app.services import bootstrap, counters, queues, tickets
from app.sites import BANK, CAMPUS, HOSPITAL
from tests.conftest import PASSCODE
from tests.helpers import join, make_counter, make_queue


def order(client, queue_id):
    return [w["token"] for w in client.get(f"/queues/{queue_id}/status").json()["waiting"]]


# ---------- order ----------

def test_long_waits_beat_new_priority_customers(client, fake_clock):
    """No starvation: a standard customer (20 min target) outranks assisted ones who arrive 15+ min later."""
    q = make_queue(client)
    join(client, q["id"])
    fake_clock.advance(14 * 60)
    join(client, q["id"], priority="assisted")
    fake_clock.advance(2 * 60)
    join(client, q["id"], priority="assisted")
    assert order(client, q["id"]) == ["A-002", "A-001", "A-003"]


def test_critical_patients_always_go_first(hospital, fake_clock):
    q = make_queue(hospital, "Urgent care", "U")
    join(hospital, q["id"])
    fake_clock.advance(5 * 3600)  # far past every target
    join(hospital, q["id"], priority="level2")
    join(hospital, q["id"], priority="level1")
    assert order(hospital, q["id"]) == ["U-003", "U-002", "U-001"]


def test_visitors_cannot_promote_themselves(client, visitor, hospital, patient):
    q = make_queue(client)
    r = visitor.post(f"/queues/{q['id']}/tickets", json={"priority": "premier"})
    assert (r.status_code, r.json()["error"]) == (403, "priority_needs_staff")
    assert join(visitor, q["id"], priority="assisted")["priority"] == "assisted"
    h = make_queue(hospital, "Urgent care", "U")
    assert patient.post(f"/queues/{h['id']}/tickets", json={"priority": "level1"}).status_code == 403
    assert patient.post(f"/queues/{h['id']}/tickets", json={"priority": "assisted"}).status_code == 400


def test_red_flag_moves_patient_up_until_triaged(hospital, patient):
    q = make_queue(hospital, "Urgent care", "U")
    c = make_counter(hospital, "Room 1", [q["id"]])
    join(patient, q["id"])
    t = join(patient, q["id"], red_flag=True, note="chest pain")
    assert (t["priority"], t["position"]) == ("level2", 1)
    row = hospital.get(f"/counters/{c['id']}/desk").json()["waiting"][0]
    assert (row["token"], row["red_flag"], row["note"]) == ("U-002", True, "chest pain")
    t = hospital.post("/tickets/U-002/priority", json={"priority": "level5"}).json()
    assert (t["red_flag"], t["position"]) == (False, 2)


def test_red_flag_is_hospital_only(client, visitor):
    q = make_queue(client)
    assert visitor.post(f"/queues/{q['id']}/tickets", json={"red_flag": True}).status_code == 400


def test_priority_only_changes_while_waiting(client):
    q = make_queue(client)
    c = make_counter(client, "Desk 1", [q["id"]])
    join(client, q["id"])
    client.post(f"/counters/{c['id']}/next")
    assert client.post("/tickets/A-001/priority", json={"priority": "premier"}).status_code == 409


# ---------- joining ----------

def test_retried_join_returns_the_same_ticket(visitor, client):
    q = make_queue(client)
    headers = {"Idempotency-Key": "kiosk-tap-0001"}
    a = visitor.post(f"/queues/{q['id']}/tickets", headers=headers).json()
    b = visitor.post(f"/queues/{q['id']}/tickets", headers=headers).json()
    assert a["key"] == b["key"] and len(order(client, q["id"])) == 1


def test_paused_queue_refuses_new_tickets(client, visitor):
    q = make_queue(client)
    client.patch(f"/queues/{q['id']}", json={"accepting": False})
    r = visitor.post(f"/queues/{q['id']}/tickets")
    assert (r.status_code, r.json()["error"]) == (409, "queue_paused")
    assert client.patch(f"/queues/{q['id']}", json={"accepting": None}).status_code == 400


def test_numbers_restart_daily_without_reusing_active_codes(client, fake_clock):
    from app import clock

    while clock.day_of(fake_clock.t + 3600) == clock.today():  # go to the last hour of the local day
        fake_clock.advance(1800)
    signed_in = client.post("/login", json={"username": "manager", "passcode": PASSCODE})
    assert signed_in.status_code == 200
    q = make_queue(client)
    old = [join(client, q["id"]) for _ in range(2)]
    client.post("/tickets/A-002/cancel")
    fake_clock.advance(3600)
    t = join(client, q["id"])  # A-001 still waits from last night, so today starts at A-002
    assert t["token"] == "A-002" and t["key"] != old[1]["key"]


def test_people_left_from_yesterday_are_cleared(client, fake_clock):
    q = make_queue(client)
    t = join(client, q["id"])
    fake_clock.advance(17 * 3600)
    client.post("/login", json={"username": "manager", "passcode": PASSCODE})
    join(client, q["id"])
    assert client.get(f"/track/{t['key']}").json()["status"] == "cancelled"


def test_asking_for_more_time(client, visitor):
    q = make_queue(client)
    t = join(visitor, q["id"])
    join(visitor, q["id"])
    r = visitor.post(f"/track/{t['key']}/delay").json()
    assert (r["position"], r["delays_left"]) == (2, 1)
    visitor.post(f"/track/{t['key']}/delay")
    assert visitor.post(f"/track/{t['key']}/delay").json()["error"] == "delay_limit"


# ---------- one tap for a ticket, one more to be seen sooner ----------

def test_ticket_needs_no_answers_and_second_tap_moves_it_up(client, visitor):
    q = make_queue(client)
    join(visitor, q["id"])
    t = visitor.post(f"/queues/{q['id']}/tickets").json()
    assert (t["position"], t["can_ask_sooner"]) == (2, True)
    t = visitor.post(f"/track/{t['key']}/sooner", json={"priority": "assisted"}).json()
    assert (t["priority"], t["position"], t["can_ask_sooner"]) == ("assisted", 1, False)
    r = visitor.post(f"/track/{t['key']}/sooner", json={"priority": "premier"})
    assert (r.status_code, r.json()["error"]) == (403, "priority_needs_staff")
    assert visitor.post(f"/track/{t['key']}/sooner", json={}).status_code == 400
    assert visitor.post(f"/track/{t['key']}/sooner", json={"red_flag": True}).status_code == 400


def test_staff_have_the_last_word_on_deadlines(campus):
    q = make_queue(campus, "Fees", "F")
    key = join(campus, q["id"])["key"]
    assert campus.post(f"/track/{key}/sooner", json={"priority": "deadline"}).json()["priority"] == "deadline"
    campus.post("/tickets/F-001/priority", json={"priority": "standard"})  # no deadline after all
    r = campus.post(f"/track/{key}/sooner", json={"priority": "deadline"})
    assert (r.status_code, r.json()["error"]) == (409, "staff_decided")
    assert campus.get(f"/track/{key}").json()["can_ask_sooner"] is False


def test_danger_sign_after_joining(hospital, patient):
    q = make_queue(hospital, "Urgent care", "U")
    c = make_counter(hospital, "Room 1", [q["id"]])
    join(patient, q["id"])
    key = join(patient, q["id"])["key"]
    hospital.post("/tickets/U-002/priority", json={"priority": "level5"})
    t = patient.post(f"/track/{key}/sooner", json={"red_flag": True}).json()  # got worse since triage
    assert (t["priority"], t["red_flag"], t["position"]) == ("level2", True, 1)
    hospital.post("/tickets/U-002/priority", json={"priority": "level1"})
    t = patient.post(f"/track/{key}/sooner", json={"red_flag": True}).json()
    assert t["priority"] == "level1"  # never lowered
    hospital.post(f"/counters/{c['id']}/next")
    assert patient.post(f"/track/{key}/sooner", json={"red_flag": True}).status_code == 409


# ---------- at the counter ----------

def test_recall_and_restore(client, fake_clock):
    q = make_queue(client)
    c = make_counter(client, "Desk 1", [q["id"]])
    join(client, q["id"])
    join(client, q["id"])
    client.post(f"/counters/{c['id']}/next")
    body = {"counter_id": c["id"]}
    assert client.post("/tickets/A-001/recall", json=body).json()["call_count"] == 2
    client.post("/tickets/A-001/skip", json=body)
    assert client.post("/tickets/A-001/recall", json=body).status_code == 409
    assert client.get(f"/counters/{c['id']}/desk").json()["missed"][0]["token"] == "A-001"
    assert client.post("/tickets/A-001/restore").json()["position"] == 1
    assert client.post("/tickets/A-001/restore").status_code == 409
    client.post(f"/counters/{c['id']}/next")
    client.post("/tickets/A-001/skip", json=body)
    fake_clock.advance(31 * 60)
    assert client.post("/tickets/A-001/restore").json()["error"] == "restore_expired"


def test_restore_does_not_create_a_double_ticket(client):
    q = make_queue(client)
    c = make_counter(client, "Desk 1", [q["id"]])
    join(client, q["id"], customer_ref="555")
    client.post(f"/counters/{c['id']}/next")
    client.post("/tickets/A-001/skip", json={"counter_id": c["id"]})
    join(client, q["id"], customer_ref="555")
    assert client.post("/tickets/A-001/restore").json()["error"] == "duplicate_customer"


def test_patient_journey_across_departments(hospital, patient, fake_clock):
    clinic = make_queue(hospital, "Clinic", "O")
    lab = make_queue(hospital, "Laboratory", "L")
    room = make_counter(hospital, "Room 1", [clinic["id"]])
    bench = make_counter(hospital, "Lab 1", [lab["id"]])
    t = join(patient, clinic["id"], name="Amina")
    fake_clock.advance(60)
    hospital.post(f"/counters/{room['id']}/next")
    fake_clock.advance(600)
    moved = hospital.post("/tickets/O-001/transfer", json={"queue_id": lab["id"], "counter_id": room["id"]}).json()
    assert (moved["token"], moved["status"], moved["queue_id"]) == ("O-001", "waiting", lab["id"])
    assert moved["due_at"] - moved["queued_at"] == 60 * 60  # half the two-hour target
    assert hospital.post(f"/counters/{room['id']}/next").status_code == 404  # room is free again, line is empty
    hospital.post(f"/counters/{bench['id']}/next")
    view = patient.get(f"/track/{t['key']}").json()
    assert [(s["queue"], s["counter"]) for s in view["journey"]] == [("Clinic", "Room 1"), ("Laboratory", "Lab 1")]
    assert hospital.get("/insights").json()["served"] == 1


def test_moving_a_waiting_ticket_keeps_its_place(client, fake_clock):
    a, b = make_queue(client, "A", "A"), make_queue(client, "B", "B")
    join(client, a["id"])
    fake_clock.advance(300)
    join(client, b["id"])
    assert client.post("/tickets/A-001/transfer", json={"queue_id": b["id"]}).json()["position"] == 1
    assert client.post("/tickets/A-001/transfer", json={"queue_id": b["id"]}).json()["error"] == "same_queue"
    assert client.post("/tickets/A-001/transfer", json={"queue_id": 99}).status_code == 404


def test_parallel_finish_and_transfer_one_winner(db_path):
    """Serve, skip, cancel and transfer race for one ticket: exactly one takes effect."""
    c0 = db.connect(db_path)
    q1, q2 = queues.create_queue(c0, "One", "A")["id"], queues.create_queue(c0, "Two", "B")["id"]
    desk = counters.create_counter(c0, "D", [q1])["id"]
    for _ in range(10):
        t = tickets.join(c0, BANK, q1)
        tickets.call_next(c0, desk)
        token = t["token_code"]
        actions = [
            lambda c: tickets.serve(c, token, desk), lambda c: tickets.skip(c, token, desk),
            lambda c: tickets.serve(c, token, desk),
            lambda c: tickets.transfer(c, BANK, token, q2, desk),
        ]
        results = []
        barrier = threading.Barrier(len(actions))

        def run(action):
            conn = db.connect(db_path)
            try:
                barrier.wait()
                action(conn)
                results.append("ok")
            except Exception as e:
                results.append(getattr(e, "status", repr(e)))
            finally:
                conn.close()

        threads = [threading.Thread(target=run, args=(a,)) for a in actions]
        [th.start() for th in threads]
        [th.join() for th in threads]
        assert sorted(map(str, results)) == ["409", "409", "409", "ok"]
    c0.close()


# ---------- estimates across the floor ----------

def test_shared_counter_is_not_counted_twice(client):
    a, b = make_queue(client, "A", "A"), make_queue(client, "B", "B")
    make_counter(client, "Shared", [a["id"], b["id"]])
    join(client, a["id"])
    join(client, b["id"])
    assert client.get("/tickets/A-001").json()["eta_seconds"] == 0
    assert client.get("/tickets/B-001").json()["eta_seconds"] == 300  # first in B, but the counter is busy with A


def test_estimate_range_brackets_the_estimate(client):
    q = make_queue(client)
    make_counter(client, "Desk 1", [q["id"]])
    for _ in range(3):
        t = join(client, q["id"])
    assert (t["eta_low_seconds"], t["eta_seconds"], t["eta_high_seconds"]) == (450, 600, 810)


def test_recommends_the_counter_that_helps_most(client):
    a, b = make_queue(client, "A", "A"), make_queue(client, "B", "B")
    make_counter(client, "A1", [a["id"]])
    a2, b1 = make_counter(client, "A2", [a["id"]]), make_counter(client, "B1", [b["id"]])
    for c in (a2, b1):
        client.patch(f"/counters/{c['id']}", json={"status": "closed"})
    for _ in range(6):
        join(client, a["id"])
    tip = client.get("/insights").json()["recommendation"]
    assert (tip["counter"], tip["longest_before_seconds"], tip["longest_after_seconds"]) == ("A2", 1500, 600)
    join(client, b["id"])  # nobody can serve B at all: that matters more
    tip = client.get("/insights").json()["recommendation"]
    assert (tip["counter"], tip["unblocked"]) == ("B1", 1)


def test_insights_figures(client, fake_clock):
    q = make_queue(client)
    c = make_counter(client, "Desk 1", [q["id"]])
    empty = client.get("/insights").json()
    assert (empty["served"], empty["average_wait_seconds"], empty["on_target"]) == (0, None, None)
    for _ in range(3):
        join(client, q["id"], name="=cmd()")
    client.post(f"/counters/{c['id']}/next")
    fake_clock.advance(100)
    client.post("/tickets/A-001/serve", json={"counter_id": c["id"]})
    fake_clock.advance(1200)
    client.post(f"/counters/{c['id']}/next")
    client.post("/tickets/A-002/serve", json={"counter_id": c["id"]})
    data = client.get("/insights").json()
    assert (data["served"], data["average_wait_seconds"], data["on_target"]) == (2, 650, 0.5)
    assert [r["token"] for r in data["at_risk"]] == ["A-003"]
    assert sum(b["arrived"] for b in data["flow"]) == 3 and sum(b["served"] for b in data["flow"]) == 2
    csv = client.get("/insights/export.csv").text
    assert "A-001" in csv and "cmd" not in csv


# ---------- demo ----------

def test_demo_day_is_consistent_and_autopilot_keeps_it_so(monkeypatch):
    import random

    monkeypatch.setenv("QUEUELESS_DEMO", "1")
    for site in (BANK, HOSPITAL, CAMPUS):
        conn = db.connect(db.ensure_ready(site.key))
        rng = random.Random(1)
        for _ in range(60):
            bootstrap.autopilot_step(conn, site, rng)
        assert conn.execute("SELECT COUNT(*) FROM service_log WHERE wait_seconds < 0 OR duration_seconds < 0").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM tickets WHERE called_at < queued_at").fetchone()[0] == 0
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
        conn.close()
