"""First-run setup, sample data and the demo autopilot."""
import logging
import random
import secrets
import sqlite3

from app import clock, config, db
from app.errors import ApiError
from app.services import counters, events, queues, staff, tickets
from app.sites import Site, get_site

log = logging.getLogger("queueless")

DEMO_PASSCODE = "demo-1234"
AUTOPILOT = "autopilot"

# name, prefix, seconds, description, location, bring, people waiting in the demo
SERVICES = {
    "bank": [
        ("Cash and deposits", "C", 180, "Pay in, withdraw, pay a bill", "Main hall", "Photo ID and your account number", 9),
        ("Accounts", "A", 600, "Open, close or change an account", "Desks, left side", "Photo ID and proof of address", 5),
        ("Cards and app", "K", 360, "Lost card, new PIN, mobile banking", "Desks, left side", "Photo ID and your phone", 4),
        ("Loans and mortgages", "L", 1200, "Apply, or ask about a loan you have", "Private rooms", "Photo ID and recent payslips", 2),
        ("Foreign currency", "F", 300, "Buy, sell or send money abroad", "Main hall", "Passport", 1),
        ("Business banking", "B", 720, "Company accounts and payroll", "Private rooms", "Company registration papers", 1),
    ],
    "hospital": [
        ("Registration", "R", 240, "First visit, or check in for an appointment", "Main entrance", "Photo ID and referral letter", 4),
        ("Urgent care", "U", 720, "New illness or injury that cannot wait", "Ground floor, Zone A", "List of medicines you take", 7),
        ("Outpatient clinic", "O", 900, "Booked visits and follow-ups", "Level 1, Zone B", "Appointment letter", 4),
        ("Laboratory", "L", 300, "Blood tests and samples", "Level 1, Zone C", "Test request form", 5),
        ("Imaging", "X", 900, "X-ray, ultrasound and CT", "Ground floor, Zone D", "Scan request form", 2),
        ("Pharmacy", "P", 240, "Collect prescribed medicines", "Main entrance", "Your prescription", 6),
    ],
    "campus": [
        ("Fees and payments", "F", 240, "Pay, get a receipt, ask for more time", "Admin block, hall 1", "Student ID and fee slip", 9),
        ("Admissions", "A", 540, "Applications and enrolment", "Admin block, hall 1", "ID and original certificates", 5),
        ("Registrar", "R", 360, "Transcripts, letters, course changes", "Admin block, hall 2", "Student ID and request form", 6),
        ("Exams office", "E", 300, "Exam forms, clashes, results", "Admin block, hall 2", "Student ID and exam slip", 4),
        ("Student cards", "S", 180, "New, lost or damaged card", "Library, ground floor", "Any photo ID", 3),
        ("IT help", "T", 420, "Accounts, Wi-Fi and email", "Library, ground floor", "Your laptop or phone", 2),
    ],
}
# name, prefixes served, open in the demo
COUNTERS = {
    "bank": [
        ("Counter 1", "C", True), ("Counter 2", "CF", True), ("Counter 3", "C", False),
        ("Desk 4", "AK", True), ("Desk 5", "AK", True), ("Desk 6", "AK", False),
        ("Room 7", "LB", True),
    ],
    "hospital": [
        ("Reception 1", "R", True), ("Reception 2", "R", False),
        ("Room 1", "U", True), ("Room 2", "U", True), ("Room 3", "UO", False), ("Room 4", "O", True),
        ("Lab 1", "L", True), ("Imaging 1", "X", True), ("Pharmacy 1", "P", True), ("Pharmacy 2", "P", False),
    ],
    "campus": [
        ("Window 1", "F", True), ("Window 2", "FS", True), ("Window 3", "F", False),
        ("Window 4", "A", True), ("Window 5", "RE", True), ("Window 6", "RE", False),
        ("Help desk", "ST", True),
    ],
}
NAMES = ("Amina Omar Grace Daniel Sofia Yusuf Mei Hannah Tariq Elena Kwame Priya Lucas Fatima Noah Ingrid Samuel "
         "Leila Marco Aisha Peter Zainab Oliver Rosa Hassan Nora Victor Maryam Ben Chloe").split()
NOTES = {
    "bank": {
        "A": ["New savings account", "Change of address"], "K": ["Card swallowed by machine", "Forgotten PIN"],
        "L": ["First home, wants rates"], "B": ["Adding a signatory"],
    },
    "hospital": {
        "U": ["Twisted ankle, swelling", "Fever since last night", "Cut on hand", "Stomach pain", "Bad headache"],
        "O": ["Blood pressure review", "Follow-up after surgery"], "L": ["Fasting blood test", "Blood count"],
        "X": ["Wrist X-ray", "Abdominal ultrasound"], "P": ["Collecting for a relative"],
    },
    "campus": {
        "F": ["Second instalment", "Needs a receipt"], "A": ["Transfer student", "Missing certificate"],
        "R": ["Transcript for a job", "Dropping a course"], "E": ["Two exams at the same time"], "T": ["Locked out of email"],
    },
}


# Children before parents, so rows can be deleted in this order and added in reverse.
DAY_TABLES = ("service_log", "tickets", "counter_queues", "counters", "queues", "events")


def prepare(path: str, site_key: str) -> None:
    """Give a brand-new database its first manager (and sample data in demo mode)."""
    site = get_site(site_key)
    conn = db.connect(path)
    try:
        if conn.execute("SELECT 1 FROM staff").fetchone():
            return
        try:
            if config.demo_mode():
                staff.create(conn, "manager", "Demo manager", "manager", DEMO_PASSCODE)
                staff.create(conn, "agent", "Demo agent", "agent", DEMO_PASSCODE)
                reset_demo(conn, site)
            else:
                passcode = config.admin_passcode() or secrets.token_urlsafe(9)
                staff.create(conn, "manager", "Manager", "manager", passcode)
                if not config.admin_passcode():
                    log.warning("%s: first manager created. Username: manager  Passcode: %s", site_key, passcode)
        except ApiError as e:
            if e.code != "duplicate_username":  # another process got there first
                raise
    finally:
        conn.close()


def reset_demo(conn: sqlite3.Connection, site: Site) -> None:
    """Replace services, counters and tickets with a busy sample day. Staff accounts are kept."""
    if isinstance(conn, sqlite3.Connection):
        with db.transaction(conn):
            _clear(conn)
        _fill(conn, site)
        return
    # Hosted database: thousands of small steps would each cross the network, so prepare the day here
    # and send it in one go. Nobody ever sees it half done.
    draft = db.connect(":memory:")
    try:
        db.migrate(draft)
        _fill(draft, site)
        with db.transaction(conn):
            _clear(conn)
            for table in reversed(DAY_TABLES):
                rows = [tuple(r) for r in draft.execute(f"SELECT * FROM {table}")]
                if rows:
                    conn.executemany(f"INSERT INTO {table} VALUES ({', '.join('?' * len(rows[0]))})", rows)
    finally:
        draft.close()


def _clear(conn: sqlite3.Connection) -> None:
    for table in DAY_TABLES:
        conn.execute(f"DELETE FROM {table}")
    db.set_meta(conn, AUTOPILOT, "0")


def _fill(conn: sqlite3.Connection, site: Site) -> None:
    rng = random.Random(7)
    now = clock.now()
    by_prefix = {}
    waiting_plan = {}
    for name, prefix, seconds, description, location, bring, waiting in SERVICES[site.key]:
        q = queues.create_queue(conn, name, prefix, seconds, description, location, bring)
        by_prefix[prefix] = q
        waiting_plan[prefix] = waiting
    desks = []
    for name, prefixes, is_open in COUNTERS[site.key]:
        c = counters.create_counter(conn, name, [by_prefix[p]["id"] for p in prefixes])
        desks.append((c["id"], prefixes, is_open))
    with db.transaction(conn):
        for prefix, q in by_prefix.items():
            _history(conn, site, rng, now, q, [cid for cid, ps, _ in desks if prefix in ps])
        for cid, _, is_open in desks:
            if not is_open:
                conn.execute("UPDATE counters SET status = 'closed' WHERE id = ?", (cid,))
        for prefix, q in by_prefix.items():
            for i in range(waiting_plan[prefix]):
                _waiting(conn, site, rng, now, q, prefix, i, waiting_plan[prefix])
        # Someone is already at most open counters.
        for cid, prefixes, is_open in desks:
            if is_open and cid != desks[1][0]:
                q = by_prefix[prefixes[0]]
                ago = int(q["default_service_seconds"] * rng.uniform(0.1, 0.7))
                # They arrived before anyone who is still waiting.
                line_age = waiting_plan[prefixes[0]] * min(q["default_service_seconds"], 300)
                arrived = now - max(line_age + rng.randint(40, 200), ago + 60)
                _insert(conn, site, rng, q, prefixes[0], arrived, None, "serving", cid, now - ago)
        # Hand out numbers in arrival order, as if the day had really happened.
        for q in by_prefix.values():
            _renumber(conn, q)
        for t in conn.execute("SELECT * FROM tickets WHERE status = 'serving' ORDER BY called_at").fetchall():
            events.record(conn, "called", "agent", t, counter_id=t["counter_id"])


def _pick_priority(site: Site, rng: random.Random):
    weights = {"bank": [14, 8, 78], "hospital": [0, 3, 22, 55, 20], "campus": [6, 16, 78]}[site.key]
    return rng.choices(site.priorities, weights)[0]


def _insert(conn, site, rng, q, prefix, created, level, status, counter_id=None, called=None, completed=None):
    level = level or _pick_priority(site, rng)
    pool = NOTES[site.key].get(prefix)
    cur = conn.execute(
        """
        INSERT INTO tickets(public_key, token_code, business_day, queue_id, name, note, priority, tier, due_at, status,
                            counter_id, created_at, queued_at, called_at, completed_at, call_count)
        VALUES (?, ?, 'demo', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) RETURNING *
        """,
        (secrets.token_urlsafe(12), secrets.token_hex(6), q["id"], rng.choice(NAMES),
         rng.choice(pool) if pool and rng.random() < 0.6 else None, level.code, level.tier,
         created + level.target_minutes * 60, status, counter_id, created, created, called, completed,
         int(called is not None)),
    )
    return cur.fetchone()


def _history(conn, site, rng, now, q, counter_ids) -> None:
    """Eight hours of finished visits with a midday rush."""
    average = q["default_service_seconds"]
    capacity = 3600 * 8 * len(counter_ids) / average
    for _ in range(int(capacity * 0.45)):
        share = rng.betavariate(2.2, 1.9)
        called = int(now - 8 * 3600 + share * (8 * 3600 - average * 2))
        rush = 1 - abs(share - 0.55)
        wait = int(rng.triangular(30, average * 4 * rush + 60, average * 1.6 * rush))
        no_show = rng.random() < 0.05
        length = int(max(30, rng.gauss(average, average * 0.25)))
        cid = rng.choice(counter_ids)
        t = _insert(conn, site, rng, q, q["prefix"], called - wait, None, "skipped" if no_show else "served", cid,
                    called, min(now, called + (90 if no_show else length)))
        if not no_show:
            conn.execute(
                "INSERT INTO service_log(ticket_id, queue_id, counter_id, priority, finished_at, wait_seconds, "
                "duration_seconds, on_target) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (t["id"], q["id"], cid, t["priority"], t["completed_at"], wait, length, int(called <= t["due_at"])),
            )


def _waiting(conn, site, rng, now, q, prefix, i, n) -> None:
    created = now - int((n - i) * rng.uniform(0.5, 1.0) * min(q["default_service_seconds"], 300)) - 20
    level = None
    if prefix == "U" and i in (2, 4):
        level = site.priority("level3" if i == 2 else site.red_flag_priority)
    t = _insert(conn, site, rng, q, prefix, created, level, "waiting")
    if level and level.code == site.red_flag_priority:
        conn.execute("UPDATE tickets SET red_flag = 1, note = 'Chest tightness, short of breath' WHERE id = ?", (t["id"],))


def _renumber(conn, q) -> None:
    number, day = 0, ""
    for t in conn.execute(
        "SELECT id, created_at, queue_id, counter_id, called_at FROM tickets WHERE queue_id = ? ORDER BY created_at, id",
        (q["id"],),
    ).fetchall():
        this_day = clock.day_of(t["created_at"])
        number = number + 1 if this_day == day else 1
        day = this_day
        token = tickets.format_token(q["prefix"], number)
        conn.execute("UPDATE tickets SET token_code = ?, business_day = ? WHERE id = ?", (token, day, t["id"]))
        conn.execute(
            "INSERT INTO events(at, type, actor, ticket_id, token, queue_id) VALUES (?, 'joined', 'self-service', ?, ?, ?)",
            (t["created_at"], t["id"], token, q["id"]),
        )
    conn.execute("UPDATE queues SET next_number = ?, number_day = ? WHERE id = ?", (number + 1, day, q["id"]))


def set_autopilot(conn: sqlite3.Connection, on: bool) -> None:
    db.set_meta(conn, AUTOPILOT, "1" if on else "0")


def autopilot_on(conn: sqlite3.Connection) -> bool:
    return db.get_meta(conn, AUTOPILOT, "0") == "1"


def claim_beat(conn: sqlite3.Connection, seconds: int) -> bool:
    """True for one caller per beat, however many copies of the app share this database."""
    return conn.execute(
        "INSERT INTO meta VALUES ('autopilot_beat', ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value "
        "WHERE CAST(value AS INTEGER) <= CAST(excluded.value AS INTEGER) - ?", (str(clock.now()), seconds),
    ).rowcount == 1


def autopilot_step(conn: sqlite3.Connection, site: Site, rng: random.Random) -> None:
    """One beat of simulated activity. Leaves alone any counter a real person used in the last 10 minutes.

    Visits last seconds here but are logged with realistic lengths, so estimates stay believable.
    """
    now = clock.now()
    open_queues = [q for q in queues.list_queues(conn) if q["accepting"]]
    (waiting,) = conn.execute("SELECT COUNT(*) FROM tickets WHERE status = 'waiting'").fetchone()
    if open_queues and waiting < 40 and rng.random() < 0.55:
        tickets.join(conn, site, rng.choice(open_queues)["id"], name=rng.choice(NAMES), by_staff=True,
                     priority=_pick_priority(site, rng).code, actor=AUTOPILOT)
    for c in counters.list_counters(conn):
        in_use = conn.execute(
            "SELECT 1 FROM events WHERE counter_id = ? AND at > ? AND actor NOT IN ('autopilot', 'system')",
            (c["id"], now - 600),
        ).fetchone()
        if c["status"] != "open" or in_use or rng.random() < 0.6:
            continue
        try:
            if c["serving_token"]:
                _backdate(conn, c["serving_token"], rng, now)
                tickets.serve(conn, c["serving_token"], c["id"], AUTOPILOT)
            else:
                tickets.call_next(conn, c["id"], AUTOPILOT)
        except ApiError:
            pass  # someone else acted first, or nobody is waiting


def _backdate(conn, token, rng, now) -> None:
    t = tickets.get_by_token(conn, token)
    average = queues.get_queue(conn, t["queue_id"])["default_service_seconds"]
    length = int(max(20, rng.gauss(average, average * 0.2)))
    shift = max(0, length - (now - t["called_at"]))
    conn.execute(
        "UPDATE tickets SET called_at = called_at - :s, queued_at = queued_at - :s, due_at = due_at - :s "
        "WHERE id = :id AND status = 'serving'", {"s": shift, "id": t["id"]},
    )
