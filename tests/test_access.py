"""Who may do what, and keeping the two editions apart."""
import pytest

from tests.conftest import PASSCODE
from tests.helpers import join, make_counter, make_queue


@pytest.mark.parametrize("method,path", [
    ("get", "/counters"), ("post", "/counters/1/next"), ("get", "/tickets/A-001"), ("post", "/tickets/A-001/cancel"),
    ("get", "/insights"), ("post", "/queues"), ("delete", "/queues/1"), ("get", "/events"), ("post", "/demo/reset"),
])
def test_staff_endpoints_need_sign_in(visitor, method, path):
    r = getattr(visitor, method)(path)
    assert (r.status_code, r.json()["error"]) == (401, "login_required")


def test_agents_work_the_desk_but_cannot_manage(client, visitor):
    q = make_queue(client)
    c = make_counter(client, "Desk 1", [q["id"]])
    assert client.post("/staff", json={"username": "sam", "display_name": "Sam", "passcode": "long-enough"}).status_code == 201
    visitor.post("/login", json={"username": "SAM", "passcode": "long-enough"})
    join(visitor, q["id"])
    assert visitor.post(f"/counters/{c['id']}/next").status_code == 200
    assert visitor.patch(f"/counters/{c['id']}", json={"status": "closed"}).status_code == 200
    for r in (visitor.get("/insights"), visitor.patch(f"/counters/{c['id']}", json={"name": "Mine"}),
              visitor.delete(f"/queues/{q['id']}")):
        assert (r.status_code, r.json()["error"]) == (403, "manager_only")


def test_bank_session_is_useless_in_the_hospital(client, patient):
    token = client.post("/login", json={"username": "manager", "passcode": PASSCODE}).json()["token"]
    headers = {"Authorization": f"Bearer {token}"}
    assert client.get("/me", headers=headers).status_code == 200
    assert patient.get("/me", headers=headers).status_code == 401


def test_editions_do_not_share_data(client, hospital):
    make_queue(client, "Cash", "C")
    assert hospital.get("/queues").json() == []


def test_lockout_after_repeated_wrong_passcodes(visitor, fake_clock):
    wrong = {"username": "manager", "passcode": "nope"}
    right = {"username": "manager", "passcode": PASSCODE}
    for _ in range(5):
        assert visitor.post("/login", json=wrong).status_code == 401
    assert visitor.post("/login", json=right).status_code == 429
    fake_clock.advance(301)
    assert visitor.post("/login", json=right).status_code == 200


def test_session_expires_and_logout_ends_it(client, fake_clock):
    assert client.get("/me").status_code == 200
    fake_clock.advance(10 * 3600)
    assert client.get("/me").status_code == 401
    client.post("/login", json={"username": "manager", "passcode": PASSCODE})
    token = client.cookies["queueless_bank"]
    client.post("/logout")
    assert client.get("/me", headers={"Authorization": f"Bearer {token}"}).status_code == 401


def test_removing_staff_ends_their_session(client, visitor):
    s = client.post("/staff", json={"username": "sam", "display_name": "Sam", "passcode": "long-enough"}).json()
    visitor.post("/login", json={"username": "sam", "passcode": "long-enough"})
    assert client.delete(f"/staff/{s['id']}").status_code == 204
    assert visitor.get("/me").status_code == 401
    own = client.get("/me").json()["id"]
    assert client.delete(f"/staff/{own}").json()["error"] == "own_account"


def test_public_views_never_show_names(client, visitor):
    q = make_queue(client)
    c = make_counter(client, "Desk 1", [q["id"]])
    for _ in range(2):
        join(visitor, q["id"], name="Zebedee", note="private matter")
    client.post(f"/counters/{c['id']}/next")
    for path in ("/board", "/queues", f"/queues/{q['id']}/status"):
        assert "Zebedee" not in visitor.get(path).text and "private" not in visitor.get(path).text
    log = client.get("/events").text
    assert "Zebedee" not in log and "private" not in log


def test_ticket_link_is_the_only_way_to_cancel_without_signing_in(client, visitor):
    q = make_queue(client)
    t = join(visitor, q["id"])
    assert visitor.post(f"/track/{t['token']}/cancel").status_code == 404
    assert visitor.get(f"/track/{t['key']}").json()["token"] == "A-001"
    assert t["key"] in client.get("/tickets/A-001").json()["key"]
    assert visitor.get(f"/track/{t['key']}/qr.svg").headers["content-type"] == "image/svg+xml"
    assert visitor.post(f"/track/{t['key']}/cancel").json()["status"] == "cancelled"
    assert visitor.post(f"/track/{t['key']}/cancel").status_code == 409


def test_demo_tools_hidden_outside_demo_mode(client):
    assert client.post("/demo/reset").status_code == 404
