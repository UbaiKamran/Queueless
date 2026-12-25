"""HTML pages. One small shell per screen; the scripts in static/js do the rest through the API."""
from pathlib import Path

from fastapi import APIRouter
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse

from app.sites import SITES

STATIC = Path(__file__).parent.parent / "static"
NAMES = {"bank": "QueueLess Bank", "hospital": "QueueLess Hospital", "campus": "QueueLess Campus"}
VIEWS = {"home": "Take a ticket", "ticket": "Your ticket", "display": "Waiting-room screen",
         "desk": "Staff desk", "manage": "Manager"}

router = APIRouter(include_in_schema=False)


@router.get("/")
def landing():
    return FileResponse(STATIC / "landing.html")


@router.get("/ui")
def old_ui():
    return RedirectResponse("/")


def _shell(site: str, view: str) -> HTMLResponse:
    html = (STATIC / "shell.html").read_text(encoding="utf-8")
    for key, value in {"{{site}}": site, "{{view}}": view, "{{title}}": f"{VIEWS[view]} · {NAMES[site]}"}.items():
        html = html.replace(key, value)
    return HTMLResponse(html)


def _add_page(site: str, view: str) -> None:
    path = {"home": f"/{site}", "ticket": f"/{site}/ticket/{{key}}"}.get(view, f"/{site}/{view}")
    router.add_api_route(path, lambda: _shell(site, view), name=f"{site}-{view}")


for _site in SITES:
    for _view in VIEWS:
        _add_page(_site, _view)
