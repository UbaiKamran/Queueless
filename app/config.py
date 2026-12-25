"""Environment settings, read on use so tests and hosts can change them."""
import os
import tempfile


def data_dir() -> str:
    if path := os.environ.get("QUEUELESS_DATA_DIR"):
        return path
    # Serverless hosts (Vercel) only allow writing to the temp folder.
    return tempfile.gettempdir() if os.environ.get("VERCEL") else "data"


def shared_database(site_key: str) -> tuple[str, str] | None:
    """(address, token) of an edition's hosted database. Without one, the edition uses a local file."""
    prefix = f"{site_key.upper()}_TURSO"
    url = os.environ.get(f"{prefix}_DATABASE_URL")
    return (url, os.environ.get(f"{prefix}_AUTH_TOKEN", "")) if url else None


def demo_mode() -> bool:
    """Demo mode fills empty databases with sample activity and shows sample logins."""
    return os.environ.get("QUEUELESS_DEMO", "1") != "0"


def admin_passcode() -> str | None:
    return os.environ.get("QUEUELESS_ADMIN_PASSCODE")


def public_url() -> str | None:
    """Address printed in ticket QR codes, e.g. http://192.168.1.20:8000."""
    url = os.environ.get("QUEUELESS_PUBLIC_URL")
    return url.rstrip("/") if url else None


SESSION_SECONDS = 10 * 3600
MAX_FAILED_LOGINS = 5
LOCKOUT_SECONDS = 5 * 60
STALE_AFTER_SECONDS = 16 * 3600
RESTORE_WINDOW_SECONDS = 30 * 60
DELAY_SECONDS = 10 * 60
MAX_DELAYS = 2
