"""The three editions. Everything that differs between bank, hospital and campus is declared here.

A priority class has a *target*: the longest a person of that class should wait. Its *tier* is
absolute: a higher tier is always called first. Within a tier the earliest deadline
(arrival + target) goes first, so urgent people jump ahead but nobody waits forever.
"""
from dataclasses import asdict, dataclass

from app.errors import ApiError


@dataclass(frozen=True)
class Priority:
    code: str
    label: str
    target_minutes: int
    help: str
    tier: int = 0
    self_service: bool = False


@dataclass(frozen=True)
class Site:
    key: str
    default_name: str
    person: str
    people: str
    priorities: tuple[Priority, ...]
    default_priority: str
    red_flag_priority: str | None = None

    def priority(self, code: str | None) -> Priority:
        code = code or self.default_priority
        for p in self.priorities:
            if p.code == code:
                return p
        allowed = ", ".join(p.code for p in self.priorities)
        raise ApiError(400, "validation_error", f"priority: must be one of {allowed}")

    def public_dict(self) -> dict:
        return {
            "site": self.key,
            "person": self.person,
            "people": self.people,
            "default_priority": self.default_priority,
            "red_flags": self.red_flag_priority is not None,
            "priorities": [asdict(p) for p in self.priorities],
        }


BANK = Site(
    key="bank",
    default_name="Central Branch",
    person="customer",
    people="customers",
    default_priority="standard",
    priorities=(
        Priority("assisted", "Assisted", 5, "Older customers, disability, pregnancy, or a small child with you",
                 self_service=True),
        Priority("premier", "Premier", 10, "Premier account holders, confirmed by staff"),
        Priority("standard", "Standard", 20, "Everyone else", self_service=True),
    ),
)

HOSPITAL = Site(
    key="hospital",
    default_name="General Hospital",
    person="patient",
    people="patients",
    default_priority="level4",
    red_flag_priority="level2",
    priorities=(
        Priority("level1", "Immediate", 0, "Life-threatening, needs care now", tier=2),
        Priority("level2", "Very urgent", 10, "Could become life-threatening", tier=1),
        Priority("level3", "Urgent", 60, "Serious but stable"),
        Priority("level4", "Standard", 120, "Routine care, no immediate danger", self_service=True),
        Priority("level5", "Non-urgent", 240, "Minor problem, safe to wait"),
    ),
)

CAMPUS = Site(
    key="campus",
    default_name="City University",
    person="student",
    people="students",
    default_priority="standard",
    priorities=(
        Priority("access", "Access", 5, "Disability, injury, pregnancy, or a small child with you", self_service=True),
        Priority("deadline", "Deadline today", 10, "A fee, form or course change is due today", self_service=True),
        Priority("standard", "Standard", 30, "Everyone else", self_service=True),
    ),
)

SITES = {s.key: s for s in (BANK, HOSPITAL, CAMPUS)}


def get_site(key: str) -> Site:
    site = SITES.get(key)
    if site is None:
        raise ApiError(404, "unknown_site", f"there is no '{key}' edition; use {', '.join(SITES)}")
    return site
