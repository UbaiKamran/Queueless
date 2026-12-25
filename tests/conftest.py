import os

import pytest
from fastapi.testclient import TestClient

from app import clock, db

PASSCODE = "test-passcode"


class FakeClock:
    def __init__(self, start: int = 1_000_000):
        self.t = start

    def __call__(self) -> int:
        return self.t

    def advance(self, seconds: int) -> None:
        self.t += seconds


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("QUEUELESS_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("QUEUELESS_DEMO", "0")
    monkeypatch.setenv("QUEUELESS_ADMIN_PASSCODE", PASSCODE)
    # QUEUELESS_TEST_HOSTED=1 runs every test through the hosted-database connection instead of a file.
    if os.environ.get("QUEUELESS_TEST_HOSTED") != "1":
        yield
        return
    from tests.hosted import Hosted

    server = Hosted(tmp_path)
    for site in ("bank", "hospital", "campus"):
        monkeypatch.setenv(f"{site.upper()}_TURSO_DATABASE_URL", server.url(site))
        monkeypatch.setenv(f"{site.upper()}_TURSO_AUTH_TOKEN", server.TOKEN)
    yield
    server.stop()


@pytest.fixture
def db_path():
    return db.ensure_ready("bank")


@pytest.fixture
def fake_clock(monkeypatch):
    fc = FakeClock()
    monkeypatch.setattr(clock, "now", fc)
    return fc


@pytest.fixture
def conn(db_path):
    c = db.connect(db_path)
    yield c
    c.close()


def _client(site: str, signed_in: bool = True):
    from app.main import app

    c = TestClient(app, base_url=f"http://testserver/api/{site}")
    if signed_in:
        r = c.post("/login", json={"username": "manager", "passcode": PASSCODE})
        assert r.status_code == 200, r.text
    return c


@pytest.fixture
def client(fake_clock):
    """A bank manager."""
    with _client("bank") as c:
        yield c


@pytest.fixture
def hospital(fake_clock):
    """A hospital manager."""
    with _client("hospital") as c:
        yield c


@pytest.fixture
def campus(fake_clock):
    """A university manager."""
    with _client("campus") as c:
        yield c


@pytest.fixture
def visitor(fake_clock):
    """Someone in the bank who is not signed in."""
    with _client("bank", signed_in=False) as c:
        yield c


@pytest.fixture
def patient(fake_clock):
    with _client("hospital", signed_in=False) as c:
        yield c
