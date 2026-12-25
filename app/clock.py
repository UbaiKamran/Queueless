import time


def now() -> int:
    return int(time.time())


def day_of(ts: int) -> str:
    """Local business day of a timestamp. Token numbers restart when it changes."""
    return time.strftime("%Y-%m-%d", time.localtime(ts))


def today() -> str:
    return day_of(now())
