from __future__ import annotations

import asyncio
import json
import logging
from typing import Any

from fastapi import APIRouter, Form, Request
from fastapi.responses import RedirectResponse

from .catalog import ordered_systems
from .security import (
    check_password,
    clear_session_cookie,
    is_admin,
    set_session_cookie,
)
from .templating import render
from .views import (
    admin_rows,
    build_cards,
    category_counts,
    choose_display,
    enrich_release,
    state_defaults,
    system_groups,
)
from .views import summary as build_summary

log = logging.getLogger("isoharbor.web")
router = APIRouter()


def _systems(request: Request):
    return ordered_systems(request.app.state.systems)


def _base_context(request: Request) -> dict[str, Any]:
    systems = _systems(request)
    summary_data = build_summary(request.app.state.store)
    return {
        "request": request,
        "catalog": request.app.state.systems,
        "systems": systems,
        "summary": summary_data,
        "stats": summary_data["stats"],
        "is_admin": is_admin(request),
        "settings": request.app.state.settings,
    }


def _safe_next(value: str | None) -> str:
    value = (value or "/admin").strip()
    if not value.startswith("/") or value.startswith("//"):
        return "/admin"
    return value


async def _sync_one_background(request: Request, system_id: str) -> None:
    try:
        await request.app.state.sync.sync_one(system_id, "follow")
    except Exception:
        log.exception("Hintergrund-Sync für %s fehlgeschlagen", system_id)


@router.get("/")
async def home(request: Request):
    context = _base_context(request)
    systems = context["systems"]
    cards = build_cards(request.app.state.store, systems)
    context["cards"] = cards
    context["categories"] = category_counts(systems)
    context["followed_count"] = sum(1 for card in cards if card["followed"])
    return render(request, "index.html", context)


@router.get("/os/{system_id}")
async def system_detail(request: Request, system_id: str):
    system = request.app.state.systems.get(system_id)
    if not system:
        return render(
            request,
            "404.html",
            {**_base_context(request), "not_found": "Dieses System gibt es nicht (mehr)."},
            status_code=404,
        )
    store = request.app.state.store
    state = store.get_state(system.id) or state_defaults(system)
    releases = store.releases_for_system(system.id)
    groups = system_groups(system, releases)
    latest_rows = [row for row in releases if row["is_latest"]]
    headline = choose_display(system, latest_rows)
    ready_rows = [row for row in releases if row["status"] == "ready"]
    context = {
        **_base_context(request),
        "system": system,
        "state": state,
        "groups": groups,
        "headline": headline,
        "release_count": len(releases),
        "ready_count": len(ready_rows),
        "ready_bytes": sum(int(row.get("size") or 0) for row in ready_rows),
        "missing_checksums": any(
            group["latest"].get("downloadable", 1)
            and not group["latest"].get("sha256")
            and not group["latest"].get("checksum_optional")
            for group in groups
        ),
        "link_only": any(not group["latest"].get("downloadable", 1) for group in groups),
        "unverified_sources": any(
            group["latest"].get("downloadable", 1)
            and not group["latest"].get("sha256")
            and group["latest"].get("checksum_optional")
            for group in groups
        ),
    }
    return render(request, "system.html", context)


@router.get("/downloads")
async def downloads_page(request: Request):
    store = request.app.state.store
    systems = request.app.state.systems
    ready = [enrich_release(row, systems) for row in store.ready_releases(500)]
    context = {
        **_base_context(request),
        "ready": ready,
    }
    return render(request, "downloads.html", context)


@router.get("/activity")
async def activity_page(request: Request):
    store = request.app.state.store
    systems = request.app.state.systems
    active = [enrich_release(row, systems) for row in store.active_downloads()]
    events = store.events(120)
    context = {
        **_base_context(request),
        "active": active,
        "events": events,
    }
    return render(request, "activity.html", context)


@router.get("/admin/login")
async def login_page(request: Request):
    if is_admin(request):
        return RedirectResponse("/admin", status_code=303)
    context = {
        **_base_context(request),
        "error": None,
        "next_url": _safe_next(request.query_params.get("next")),
        "password_file": request.app.state.settings.data_dir / "admin-password.txt",
    }
    return render(request, "login.html", context)


@router.post("/admin/login")
async def login_submit(
    request: Request,
    password: str = Form(""),
    next: str = Form("/admin"),
):
    next_url = _safe_next(next)
    if not check_password(request, password):
        await asyncio.sleep(0.6)
        context = {
            **_base_context(request),
            "error": "Das Passwort stimmt nicht.",
            "next_url": next_url,
            "password_file": request.app.state.settings.data_dir / "admin-password.txt",
        }
        return render(request, "login.html", context, status_code=401)
    response = RedirectResponse(next_url, status_code=303)
    set_session_cookie(response, request)
    return response


@router.post("/admin/logout")
async def logout(request: Request):
    response = RedirectResponse("/", status_code=303)
    clear_session_cookie(response)
    return response


@router.get("/admin")
async def admin_page(request: Request):
    if not is_admin(request):
        return RedirectResponse("/admin/login?next=/admin", status_code=303)
    store = request.app.state.store
    systems = _systems(request)
    rows = admin_rows(store, systems)
    for row in rows:
        state = row["state"]
        system = row["system"]
        row["selected_channels"] = _state_list(
            state.get("channels"), [channel.id for channel in system.default_channels]
        )
        row["selected_variants"] = _state_list(state.get("variants"), [system.main_variant.id])
        row["selected_arches"] = _state_list(state.get("arches"), [system.arches[0].id])
    failed = [enrich_release(row, request.app.state.systems) for row in store.failed_releases(20)]
    context = {
        **_base_context(request),
        "rows": rows,
        "failed": failed,
        "events": store.events(20),
        "followed_count": sum(1 for row in rows if row["state"]["followed"]),
    }
    return render(request, "admin.html", context)


def _state_list(raw: str | None, fallback: list[str]) -> list[str]:
    try:
        parsed = json.loads(raw or "[]")
    except ValueError:
        return fallback
    return [str(item) for item in parsed] or fallback


@router.post("/admin/systems/{system_id}")
async def admin_update_system(request: Request, system_id: str):
    if not is_admin(request):
        return RedirectResponse("/admin/login?next=/admin", status_code=303)
    system = request.app.state.systems.get(system_id)
    if not system:
        return RedirectResponse("/admin", status_code=303)
    store = request.app.state.store
    previous = store.get_state(system.id) or state_defaults(system)
    form = await request.form()

    keep_raw = str(form.get("keep_versions", "1"))
    try:
        keep = max(1, min(99, int(keep_raw)))
    except ValueError:
        keep = 1

    variants = [value for value in form.getlist("variants") if system.variant(value) is not None]
    arches = [
        value for value in form.getlist("arches") if value in {arch.id for arch in system.arches}
    ]
    channels = [
        value
        for value in form.getlist("channels")
        if value in {channel.id for channel in system.channels}
    ]

    followed = 1 if form.get("followed") else 0
    auto_download = 1 if form.get("auto_download") else 0

    store.update_state(
        system.id,
        followed=followed,
        auto_download=auto_download,
        keep_versions=keep,
        variants=variants,
        arches=arches or [system.arches[0].id],
        channels=channels,
    )
    store.log("info", "Mirror-Einstellungen aktualisiert.", system.id)

    previous_keep = int(previous.get("keep_versions") or 1)
    if previous_keep != keep:
        request.app.state.downloads.enforce_keep(system.id, keep)

    if followed and auto_download:
        request.app.state.sync.queue_latest(system)
    if followed and not previous.get("followed"):
        asyncio.create_task(
            _sync_one_background(request, system.id),
            name=f"sync-{system.id}",
        )
        request.app.state.store.log(
            "info", "System wird verfolgt; Synchronisierung gestartet.", system.id
        )

    return RedirectResponse("/admin?saved=1", status_code=303)


@router.post("/admin/sync")
async def admin_sync(request: Request):
    if not is_admin(request):
        return RedirectResponse("/admin/login?next=/admin", status_code=303)
    started = request.app.state.sync.start_sync_all("manual")
    if not started:
        return RedirectResponse("/admin?sync=1", status_code=303)
    return RedirectResponse("/admin?sync=1", status_code=303)
