<div align="center">

# QueueLess

**Take a ticket in one tap. Wait anywhere. Get called fairly.**

A live queue management system for banks, hospitals and universities.

![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-009688?logo=fastapi&logoColor=white)
![SQLite](https://img.shields.io/badge/SQLite-003B57?logo=sqlite&logoColor=white)
![Tests: 111 passing](https://img.shields.io/badge/tests-111%20passing-2ea44f)
![No build step](https://img.shields.io/badge/frontend-no%20build%20step-555)

[![Open the live demo](https://img.shields.io/badge/Open%20the%20live%20demo-queuelessapp.vercel.app-0b4f3c?style=for-the-badge&logo=vercel&logoColor=white)](https://queuelessapp.vercel.app)

[Live demo](#live-demo) · [Quick start](#quick-start) · [Tour](#a-two-minute-tour) · [How it works](#how-it-works) · [API](#api) · [Tests](#tests)

<a href="https://queuelessapp.vercel.app"><img src="docs/screenshots/landing.png" alt="The QueueLess start page, with a separate design for the bank, hospital and campus editions" width="880"></a>

</div>

## Live demo

**<https://queuelessapp.vercel.app>** runs in the browser, on a phone or a computer. Nothing to install.

| Edition | Take a ticket | Waiting room | Staff desk | Manager |
|---|:---:|:---:|:---:|:---:|
| **Bank** | [Open](https://queuelessapp.vercel.app/bank) | [Open](https://queuelessapp.vercel.app/bank/display) | [Open](https://queuelessapp.vercel.app/bank/desk) | [Open](https://queuelessapp.vercel.app/bank/manage) |
| **Hospital** | [Open](https://queuelessapp.vercel.app/hospital) | [Open](https://queuelessapp.vercel.app/hospital/display) | [Open](https://queuelessapp.vercel.app/hospital/desk) | [Open](https://queuelessapp.vercel.app/hospital/manage) |
| **Campus** | [Open](https://queuelessapp.vercel.app/campus) | [Open](https://queuelessapp.vercel.app/campus/display) | [Open](https://queuelessapp.vercel.app/campus/desk) | [Open](https://queuelessapp.vercel.app/campus/manage) |

Take a ticket on your phone, open the waiting room on a computer, and watch both change by themselves.
Staff and manager pages have one-tap demo sign-in. The demo is shared and public, so please do not
enter real personal details.

## Why QueueLess

Most queues fail people in three ways: you have to stand in them, nobody can tell you how long they
will take, and whoever is "priority" can keep everyone else waiting forever.

QueueLess fixes each one:

- **Wait anywhere.** One tap gives you a ticket with no form and no sign-up. Follow it from your phone.
- **Know how long.** Each ticket shows a realistic range, such as "13 to 20 min", based on how fast the
  open counters are actually working.
- **Fair by design.** Urgent people go sooner, but every person has a target wait, so nobody is forgotten.

It began at the **Cloud Forge AI Hackathon '26**, built by team **We4** as a two-hour prototype. This
is version 2: three complete editions on one engine.

## One engine, three editions

| Bank | Hospital | Campus |
|:---:|:---:|:---:|
| <img src="docs/screenshots/bank-ticket.png" alt="Bank ticket C-227, styled like a banknote" width="250"> | <img src="docs/screenshots/hospital-ticket.png" alt="Hospital ticket R-114, showing the patient's route" width="250"> | <img src="docs/screenshots/campus-ticket.png" alt="Campus ticket F-173, styled like a stamped index card" width="250"> |
| A ticket like a banknote | One ticket across departments, drawn as a route | A stamped card that says what to bring |

The editions have separate databases, staff accounts, priority rules, wording and design.

| | Bank | Hospital | Campus |
|---|---|---|---|
| **Priority and target wait** | Assisted 5 min, Premier 10, Standard 20 | Five triage levels, from "Immediate" to "Non-urgent" | Access 5 min, Deadline today 10, Standard 30 |
| **Who decides** | Customers can ask for Assisted; staff set Premier | Only staff can triage | Students can ask; staff can overrule |
| **Optional second tap** | "I need to be seen sooner" | "I feel seriously unwell", which alerts staff at once | "My deadline is today" |

## Features

**For visitors**
- One-tap tickets, with a QR code to move the ticket to another phone
- Live position and expected wait
- Ask for more time or cancel from the ticket page
- Self-service kiosk mode

**For staff**
- Keyboard shortcuts to call, recall, finish, mark a no-show or transfer
- Transfers that keep the same ticket from one department to the next
- No-shows can go back in line for 30 minutes

**For managers**
- Advice on which counter to open next, and how much time it would save
- Average waits, targets met, and who is likely to miss theirs
- CSV export and an append-only activity log

**For the waiting room**
- A large display that updates itself, with optional voice calls

<table>
  <tr>
    <td width="50%"><img src="docs/screenshots/hospital-display.png" alt="Hospital waiting-room screen showing the tickets being called and coming up"></td>
    <td width="50%"><img src="docs/screenshots/bank-desk.png" alt="Bank staff desk with the next customer and the line"></td>
  </tr>
  <tr>
    <td align="center">Waiting-room screen</td>
    <td align="center">Staff desk</td>
  </tr>
  <tr>
    <td colspan="2"><img src="docs/screenshots/bank-manage.png" alt="Manager page recommending which desk to open, with figures and a chart of the day"></td>
  </tr>
  <tr>
    <td colspan="2" align="center">Manager page, recommending the next counter to open</td>
  </tr>
</table>

<sub>Screenshots show the built-in sample data. All names are made up.</sub>

## Quick start

You need Python 3.11 or newer.

```
git clone https://github.com/UbaiKamran/Queueless.git
cd Queueless
```

**Windows (PowerShell)**

```powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt
.\.venv\Scripts\python -m app
```

**macOS / Linux**

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m app
```

Open <http://127.0.0.1:8000>. The first start loads a sample day into each edition.

| Screen | Address (`bank`, `hospital` or `campus`) |
|---|---|
| Take a ticket | `/bank` |
| Self-service kiosk | `/bank?kiosk` |
| Waiting-room screen | `/bank/display` |
| Staff desk | `/bank/desk` |
| Manager | `/bank/manage` |

**Demo sign-in:** use the one-tap buttons, or `agent` / `manager` with passcode `demo-1234`.

## A two-minute tour

1. Open `/hospital/display` in one window and `/hospital/desk` in another. Sign in as an agent and
   choose **Room 1**.
2. On `/hospital`, tap **Urgent care**. That is the ticket. Tap **I feel seriously unwell** and it jumps
   to the top of the desk, marked for assessment.
3. At the desk, press **Triage** and set a level. Then <kbd>D</kbd> finishes the current visit and
   <kbd>N</kbd> calls the next. The phone and the waiting-room screen change by themselves.
4. Press <kbd>T</kbd> to send the patient to Pharmacy. Same ticket, next stop on their route.
5. On `/bank/manage`, see which counter to open next and why. Press **Simulate a busy day** to watch
   everything move.

For a scripted version through the API, keep the server running and run `demo.py` with the same Python
in a second terminal.

## How it works

<img src="docs/diagrams/architecture.png" alt="Screens send requests to the FastAPI routers. Tickets and the engine use one SQLite file per edition. Changes reach the screens through server-sent events." width="880">

### Who is next

Strict priority starves people: with a steady flow of urgent arrivals, everyone else waits forever.
QueueLess gives each class a **target wait** and calls the **earliest deadline** (arrival + target)
first. An assisted bank customer overtakes someone who has just arrived, but not someone who has
already waited 16 minutes.

That would be wrong for life-threatening cases, so triage levels 1 and 2 sit in absolute tiers that
always go first. The whole rule is one index: `tier DESC, due_at, id`.

### Wait estimates

Each read plays the floor forward. Whenever a counter frees up, it takes the first person in calling
order from the services it covers, at that counter's own recent pace (its last 10 visits, or the
service default). All queues are simulated together, so a counter shared by two services is never
counted twice. Running it again at a quick and a slow pace gives the range people see.

Positions and estimates are never stored, so they cannot go stale.

### Which counter to open

The manager's advice uses the same simulation. It replays the floor once per closed counter and
suggests the one that helps most, putting services nobody covers first.

### No ticket handled twice

- Every state change is one conditional `UPDATE ... WHERE status = <expected>` in a `BEGIN IMMEDIATE`
  transaction. Whoever comes second gets a `409`.
- A unique index makes the database itself refuse two people at one counter.
- Joining accepts an `Idempotency-Key`, so a double tap or a retry returns the same ticket.

<img src="docs/diagrams/ticket-states.png" alt="Ticket states: waiting, serving, served, skipped and cancelled, with the actions that move between them" width="500">

### Live screens

Database triggers bump a revision number on every visible change. Screens listen over server-sent
events and refetch when it moves, whichever process made the change. They also refresh every 15
seconds, so they keep working if the stream is blocked.

### Privacy and security

- Tickets have a random secret link. Knowing "C-014" lets nobody see or cancel it.
- Public screens show ticket numbers only. Names and notes are visible to signed-in staff.
- Passcodes are salted scrypt hashes. Five wrong tries lock an account for five minutes.
- Sessions use HttpOnly, SameSite=Strict cookies. A session from one edition is useless in the others.
- The activity log is append-only and never contains names.

## Tech stack

| Layer | Choice | Why |
|---|---|---|
| Backend | Python, FastAPI, Pydantic v2 | Typed requests and automatic API docs |
| Database | SQLite through the standard library; optionally hosted SQLite ([Turso](https://turso.tech)) | Nothing to install; the same safety rules in plain SQL run in both places |
| Frontend | Plain ES modules and CSS | No build step, no CDN; works offline apart from `/docs` |
| Live updates | Server-sent events | One-way updates without WebSocket complexity |
| Tests | pytest, with real threads | Races are tested, not assumed |

## API

Interactive docs are at `/docs`, and [API_EXAMPLES.md](API_EXAMPLES.md) has `curl` commands. All paths
start with `/api/bank`, `/api/hospital` or `/api/campus`. Errors are always
`{"error": "<code>", "message": "<text>"}`.

<details>
<summary><strong>All endpoints</strong></summary>

| Who | Endpoints |
|---|---|
| Anyone | `GET /config` `/queues` `/queues/{id}/status` `/board` `/stream`; `POST /queues/{id}/tickets` |
| Ticket holder | `GET /track/{key}` `/track/{key}/qr.svg`; `POST /track/{key}/sooner` `/delay` `/cancel` |
| Staff | `POST /login` `/logout`; `GET /me` `/counters` `/counters/{id}/desk` `/tickets/{token}`; `PATCH /counters/{id}`; `POST /counters/{id}/next`; `POST /tickets/{token}/serve` `/skip` `/recall` `/restore` `/transfer` `/priority` `/cancel` |
| Manager | `POST /queues` `/counters` `/staff`; `PATCH /queues/{id}` `/config`; `DELETE /queues/{id}` `/counters/{id}` `/staff/{id}`; `GET /staff` `/insights` `/insights/export.csv` `/events` |

</details>

## Settings

| Variable | Default | Purpose |
|---|---|---|
| `QUEUELESS_DEMO` | `1` | `0` turns off sample data, the demo sign-in and the demo tools |
| `QUEUELESS_ADMIN_PASSCODE` | random, printed once | First manager's passcode when demo mode is off |
| `QUEUELESS_DATA_DIR` | `data` | Folder for `bank.db`, `hospital.db` and `campus.db` |
| `QUEUELESS_PUBLIC_URL` | address of the request | Address inside ticket QR codes |
| `BANK_TURSO_DATABASE_URL`, `BANK_TURSO_AUTH_TOKEN` | none | Use a hosted database instead of `bank.db`. Same for `HOSPITAL_` and `CAMPUS_` |

> [!IMPORTANT]
> Set `QUEUELESS_DEMO=0` before the first real start, because the demo passcode is public. A database
> already created in demo mode keeps its demo accounts, so start with an empty data folder.

**Try it with a phone on the same Wi-Fi:** run `python -m app --host 0.0.0.0` and set
`QUEUELESS_PUBLIC_URL` to your computer's address, such as `http://192.168.1.20:8000`.

## Tests

```powershell
.\.venv\Scripts\python -m pytest -q
```

111 tests. The concurrency ones use real threads with separate connections: 30 people joining at once,
five counters calling one person, and finish, no-show and transfer racing for the same ticket. Set
`QUEUELESS_TEST_HOSTED=1` to run the same tests through the hosted-database connection.

## Project structure

```
app/
  sites.py        what differs between the editions: priorities, targets, wording
  services/       engine.py (order, estimates, advice), tickets.py (state machine), insights.py, ...
  routers/        public.py, desk.py, manage.py (by role) and pages.py (HTML)
  live.py         server-sent events
  db.py           connections, migrations, transactions
  remote.py       the same connection for a hosted database
  static/         one script per screen, a shared base stylesheet and one per edition
tests/            pytest suite
docs/             screenshots and diagrams
demo.py           scripted walkthrough
index.py          entry point for Vercel
```

## Assumptions and limits

- **Not a medical device.** Triage levels follow the common five-level pattern with example targets.
  A hospital must set its own and have clinicians approve them.
- Token numbers restart each day. Tickets still waiting after 16 hours are cancelled.
- Someone sent on from a counter gets half the usual target, because they have already waited once.
- Estimates cannot foresee future arrivals; a rush of urgent cases will lengthen them.
- Deleting a counter returns its current ticket to the line. Deleting a queue deletes its tickets.
- SQLite suits one site on one server. Several sites would need Postgres.
- On Vercel (`index.py`, `vercel.json`) many copies of the app run at once and none keeps files, so
  each edition needs its hosted database variables. Without them, data sits in a temporary folder and
  can vanish. [`app/remote.py`](app/remote.py) speaks Turso's HTTP protocol directly, so there is no
  extra package. If a hosted connection breaks while a change is being saved, the person sees an error
  and should check their ticket before trying again.
- The live demo is public, including its sign-in, so anyone can change or reset its sample data.

## Credits

Built by team **We4** at the Cloud Forge AI Hackathon '26.

Fonts: Besley, Public Sans, Atkinson Hyperlegible Next, Schibsted Grotesk and Courier Prime, under the
SIL Open Font License (texts in [`app/static/fonts`](app/static/fonts)).
