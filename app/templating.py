from __future__ import annotations

from pathlib import Path

from fastapi import Request
from fastapi.templating import Jinja2Templates

from . import __version__
from .catalog import CATEGORY_LABELS
from .views import (
    STATUS_CLASSES,
    STATUS_LABELS,
    format_dt,
    human_size,
    short_hash,
)

TEMPLATE_DIR = Path(__file__).resolve().parent / "templates"

templates = Jinja2Templates(directory=str(TEMPLATE_DIR))
templates.env.filters["bytes"] = human_size
templates.env.filters["dt"] = format_dt
templates.env.filters["relative"] = lambda value: format_dt(value, relative=True)
templates.env.filters["status_label"] = lambda value: STATUS_LABELS.get(value, value)
templates.env.filters["status_class"] = lambda value: STATUS_CLASSES.get(value, "muted")
templates.env.filters["short_hash"] = short_hash
templates.env.filters["sync_label"] = lambda value: {
    "ok": "Bereit",
    "idle": "Bereit",
    "running": "Läuft",
    "partial": "Teilweise",
    "error": "Fehler",
}.get(value, value)
templates.env.globals["app_version"] = __version__
templates.env.globals["category_labels"] = CATEGORY_LABELS


def render(request: Request, name: str, context: dict, *, status_code: int = 200):
    context = dict(context)
    context["sync_running"] = bool(
        getattr(request.app.state, "sync", None) and request.app.state.sync.running
    )
    return templates.TemplateResponse(
        request=request,
        name=name,
        context=context,
        status_code=status_code,
    )
