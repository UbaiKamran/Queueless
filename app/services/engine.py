"""The queueing model: who is next, when each person will be called, and what would help.

Nothing here is stored. Every read builds a `Floor` (open counters, who they are serving, who is
waiting) and plays it forward: whenever a counter frees up it takes the first person, in calling
order, from the services it covers. Because the whole floor is simulated at once, a counter shared
by several services is never counted twice.
"""
import heapq
import math
import sqlite3
import statistics
from collections import deque
from dataclasses import dataclass, field, replace

from app import clock

HISTORY = 10
CALL_ORDER = "tier DESC, due_at ASC, id ASC"
NO_OPEN_COUNTER = "no_open_counter"
EXPECTED, QUICK, SLOW = 0, 1, 2


@dataclass(frozen=True)
class Waiting:
    id: int
    queue_id: int
    tier: int
    due_at: int

    @property
    def key(self) -> tuple:
        return (-self.tier, self.due_at, self.id)


@dataclass
class Counter:
    id: int
    name: str
    is_open: bool
    # queue id -> (expected, quick, slow) seconds per person
    pace: dict[int, tuple[float, float, float]] = field(default_factory=dict)
    serving_elapsed: int | None = None
    serving_pace: tuple[float, float, float] = (0.0, 0.0, 0.0)

    def free_in(self, scenario: int) -> float:
        if self.serving_elapsed is None:
            return 0.0
        return max(0.0, self.serving_pace[scenario] - self.serving_elapsed)


@dataclass
class Floor:
    now: int
    counters: list[Counter]
    waiting: list[Waiting]

    def simulate(self, scenario: int = EXPECTED) -> dict[int, float]:
        """Seconds until each waiting ticket is called. Tickets nobody can serve are absent."""
        lines: dict[int, deque[Waiting]] = {}
        for w in self.waiting:
            lines.setdefault(w.queue_id, deque()).append(w)
        heap = [(c.free_in(scenario), c.id, c.pace) for c in self.counters if c.is_open]
        heapq.heapify(heap)
        starts: dict[int, float] = {}
        while heap:
            at, cid, pace = heapq.heappop(heap)
            line = min((lines[q] for q in pace if lines.get(q)), key=lambda l: l[0].key, default=None)
            if line is None:
                continue  # nothing left this counter can take
            w = line.popleft()
            starts[w.id] = at
            heapq.heappush(heap, (at + pace[w.queue_id][scenario], cid, pace))
        return starts

    def estimates(self) -> dict[int, dict]:
        expected, quick, slow = (self.simulate(s) for s in (EXPECTED, QUICK, SLOW))
        return {
            i: {
                "eta_seconds": math.ceil(at),
                "eta_low_seconds": math.floor(min(at, quick[i], slow[i])),
                "eta_high_seconds": math.ceil(max(at, quick[i], slow[i])),
            }
            for i, at in expected.items()
        }

    def estimate_new(self, queue_id: int, target_seconds: int, tier: int = 0) -> dict | None:
        """What someone joining right now would be told."""
        ghost = Waiting(2**62, queue_id, tier, self.now + target_seconds)
        waiting = sorted([*self.waiting, ghost], key=lambda w: w.key)
        return replace(self, waiting=waiting).estimates().get(ghost.id)

    def is_covered(self, queue_id: int) -> bool:
        return any(c.is_open and queue_id in c.pace for c in self.counters)

    def positions(self) -> dict[int, int]:
        seen: dict[int, int] = {}
        out = {}
        for w in self.waiting:
            out[w.id] = seen[w.queue_id] = seen.get(w.queue_id, 0) + 1
        return out

    def best_counter_to_open(self) -> dict | None:
        """Replay the floor once per closed counter and return the opening that helps most."""
        if not self.waiting:
            return None
        before = self.simulate()
        best = None
        for c in self.counters:
            if c.is_open:
                continue
            trial = [replace(x, is_open=True) if x.id == c.id else x for x in self.counters]
            after = replace(self, counters=trial).simulate()
            unblocked = len(after) - len(before)
            saved = sum(before[i] - after[i] for i in before)
            if unblocked == 0 and saved / len(self.waiting) < 60:
                continue  # not worth a member of staff
            option = {
                "counter_id": c.id,
                "counter": c.name,
                "unblocked": unblocked,
                "average_saved_seconds": round(saved / len(before)) if before else 0,
                "longest_before_seconds": math.ceil(max(before.values(), default=0)),
                "longest_after_seconds": math.ceil(max(after.values(), default=0)),
            }
            if best is None or (unblocked, saved) > best[0]:
                best = ((unblocked, saved), option)
        return best[1] if best else None


def service_pace(conn: sqlite3.Connection, counter_id: int, queue_id: int, default: int) -> tuple[float, float, float]:
    """(expected, quick, slow) from this counter's last services, or the service default without history."""
    times = [r[0] for r in conn.execute(
        "SELECT duration_seconds FROM service_log WHERE counter_id = ? AND queue_id = ? ORDER BY id DESC LIMIT ?",
        (counter_id, queue_id, HISTORY),
    )]
    mean = statistics.fmean(times) if times else float(default)
    if len(times) >= 4:
        q1, _, q3 = statistics.quantiles(times, n=4)
        return mean, max(0.0, min(q1, mean)), max(q3, mean)
    return mean, mean * 0.75, mean * 1.35


def load_floor(conn: sqlite3.Connection) -> Floor:
    now = clock.now()
    default = {r["id"]: r["default_service_seconds"] for r in conn.execute("SELECT * FROM queues")}
    counters = {
        r["id"]: Counter(r["id"], r["name"], r["status"] == "open")
        for r in conn.execute("SELECT id, name, status FROM counters ORDER BY id")
    }
    for r in conn.execute("SELECT counter_id, queue_id FROM counter_queues"):
        cid, qid = r
        counters[cid].pace[qid] = service_pace(conn, cid, qid, default[qid])
    for r in conn.execute("SELECT counter_id, queue_id, called_at FROM tickets WHERE status = 'serving'"):
        c = counters[r["counter_id"]]
        c.serving_elapsed = max(0, now - r["called_at"])
        c.serving_pace = c.pace.get(r["queue_id"]) or service_pace(conn, c.id, r["queue_id"], default[r["queue_id"]])
    waiting = [
        Waiting(*r) for r in conn.execute(
            f"SELECT id, queue_id, tier, due_at FROM tickets WHERE status = 'waiting' ORDER BY {CALL_ORDER}"
        )
    ]
    return Floor(now, list(counters.values()), waiting)
