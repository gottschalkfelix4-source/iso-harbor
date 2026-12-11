from __future__ import annotations

import asyncio
import logging
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from .catalog import System, ordered_systems
from .security import require_admin_api
from .views import (
    build_cards,
    enrich_release,
    state_defaults,
    system_groups,
)
from .views import summary as build_summary

log = logging.getLogger("isoharbor.api")
router = APIRouter(prefix="/api")


def _systems(request: Request) -> list[System]:
    return ordered_systems(request.app.state.systems)


def _release_public(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": row["id"],
        "system_id": row["system_id"],
        "channel": row["channel"],
        "version": row["version"],
        "sort_version": row.get("sort_version"),
        "variant": row["variant"],
        "arch": row["arch"],
        "filename": row["filename"],
        "url": row["url"],
        "size": row.get("size"),
        "sha256": row.get("sha256"),
        "released_at": row.get("released_at"),
        "downloadable": bool(row.get("downloadable", 1)),
        "checksum_optional": bool(row.get("checksum_optional")),
        "status": row["status"],
        "verified": bool(row.get("verified")),
        "bytes_done": row.get("bytes_done"),
        "error": row.get("error"),
        "is_latest": bool(row.get("is_latest")),
        "first_seen": row.get("first_seen"),
        "updated_at": row.get("updated_at"),
        "download_url": f"/files/{row['id']}" if row["status"] == "ready" else None,
    }


class SystemUpdate(BaseModel):
    followed: bool | None = None
    auto_download: bool | None = None
    keep_versions: int | None = Field(default=None, ge=1, le=99)
    variants: list[str] | None = None
    arches: list[str] | None = None
    channels: list[str] | None = None


class DownloadRequest(BaseModel):
    force: bool = False


@router.get("/systems")
async def list_systems(request: Request):
    cards = build_cards(request.app.state.store, _systems(request))
    result = []
    for card in cards:
        system = card["system"]
        display = card["display"]
        result.append(
            {
                "id": system.id,
                "name": system.name,
                "category": system.category,
                "section": system.section,
                "description": system.description,
                "homepage": system.homepage,
                "color": system.color,
                "followed": card["followed"],
                "ready_count": card["ready_count"],
                "ready_bytes": card["ready_bytes"],
                "release_count": card["release_count"],
                "latest": _release_public(display) if display else None,
            }
        )
    return {"systems": result, "count": len(result)}


@router.get("/systems/{system_id}")
async def get_system(request: Request, system_id: str):
    system = request.app.state.systems.get(system_id)
    if not system:
        raise HTTPException(404, "System nicht gefunden")
    store = request.app.state.store
    state = store.get_state(system_id) or state_defaults(system)
    releases = store.releases_for_system(system_id)
    groups = system_groups(system, releases)
    return {
        "system": {
            "id": system.id,
            "name": system.name,
            "category": system.category,
            "description": system.description,
            "homepage": system.homepage,
            "channels": [{"id": c.id, "name": c.name} for c in system.channels],
            "variants": [{"id": v.id, "name": v.name, "main": v.main} for v in system.variants],
            "arches": [{"id": a.id, "name": a.name} for a in system.arches],
        },
        "state": state,
        "groups": [
            {
                "channel": group["channel"],
                "variant": group["variant"],
                "arch": group["arch"],
                "latest": _release_public(group["latest"]),
                "older": [_release_public(row) for row in group["older"]],
            }
            for group in groups
        ],
    }


@router.get("/stats")
async def stats(request: Request):
    data = build_summary(request.app.state.store)
    data["sync_running"] = request.app.state.sync.running
    data["queued"] = request.app.state.downloads.queued_count
    return data


@router.get("/activity")
async def activity(request: Request):
    store = request.app.state.store
    systems = request.app.state.systems
    active = [enrich_release(row, systems) for row in store.active_downloads()]
    events = store.events(50)
    return {
        "active": active,
        "events": events,
        "sync_running": request.app.state.sync.running,
        "stats": store.stats(),
    }


@router.get("/sync/status")
async def sync_status(request: Request):
    data = build_summary(request.app.state.store)
    data["running"] = request.app.state.sync.running
    return data


@router.post("/admin/sync", dependencies=[Depends(require_admin_api)])
async def admin_sync(request: Request):
    started = request.app.state.sync.start_sync_all("manual")
    return {"ok": True, "started": started}


@router.post("/admin/systems/{system_id}/sync", dependencies=[Depends(require_admin_api)])
async def admin_sync_system(request: Request, system_id: str):
    if system_id not in request.app.state.systems:
        raise HTTPException(404, "System nicht gefunden")

    async def job():
        try:
            await request.app.state.sync.sync_one(system_id, "manual")
        except Exception:
            log.exception("Sync für %s fehlgeschlagen", system_id)

    asyncio.create_task(job(), name=f"sync-{system_id}")
    return {"ok": True, "started": True}


@router.patch("/admin/systems/{system_id}", dependencies=[Depends(require_admin_api)])
async def admin_update_system(request: Request, system_id: str, update: SystemUpdate):
    system = request.app.state.systems.get(system_id)
    if not system:
        raise HTTPException(404, "System nicht gefunden")
    store = request.app.state.store
    previous = store.get_state(system_id) or state_defaults(system)
    fields: dict[str, Any] = {}

    if update.followed is not None:
        fields["followed"] = 1 if update.followed else 0
    if update.auto_download is not None:
        fields["auto_download"] = 1 if update.auto_download else 0
    if update.keep_versions is not None:
        fields["keep_versions"] = update.keep_versions
    if update.variants is not None:
        invalid = set(update.variants) - {variant.id for variant in system.variants}
        if invalid:
            raise HTTPException(400, f"Unbekannte Varianten: {', '.join(sorted(invalid))}")
        fields["variants"] = update.variants
    if update.arches is not None:
        invalid = set(update.arches) - {arch.id for arch in system.arches}
        if invalid:
            raise HTTPException(400, f"Unbekannte Architekturen: {', '.join(sorted(invalid))}")
        fields["arches"] = update.arches or [system.arches[0].id]
    if update.channels is not None:
        invalid = set(update.channels) - {channel.id for channel in system.channels}
        if invalid:
            raise HTTPException(400, f"Unbekannte Kanäle: {', '.join(sorted(invalid))}")
        fields["channels"] = update.channels

    if fields:
        store.update_state(system_id, **fields)
        store.log("info", "Mirror-Einstellungen aktualisiert.", system_id)

    if "keep_versions" in fields:
        request.app.state.downloads.enforce_keep(system_id, fields["keep_versions"])

    state = store.get_state(system_id)
    if state and state.get("followed") and state.get("auto_download"):
        request.app.state.sync.queue_latest(system)
    if state and state.get("followed") and not previous.get("followed"):

        async def job():
            try:
                await request.app.state.sync.sync_one(system_id, "follow")
            except Exception:
                log.exception("Follow-Sync für %s fehlgeschlagen", system_id)

        asyncio.create_task(job(), name=f"follow-{system_id}")

    return {"ok": True, "state": state}


@router.post("/admin/releases/{release_id}/download", dependencies=[Depends(require_admin_api)])
async def admin_download(request: Request, release_id: int, body: DownloadRequest | None = None):
    release = request.app.state.store.get_release(release_id)
    if not release:
        raise HTTPException(404, "Release nicht gefunden")
    if not release.get("downloadable", 1):
        raise HTTPException(
            400,
            "Für diesen Eintrag gibt es nur eine offizielle Downloadseite, keine direkte Datei.",
        )
    if release["status"] == "ready":
        return {"ok": True, "status": "ready", "download_url": f"/files/{release_id}"}
    force = bool(body.force) if body else False
    queued = request.app.state.downloads.enqueue(release_id, force=force)
    if not queued:
        if request.app.state.downloads.is_pending(release_id):
            return {"ok": True, "status": "already_queued"}
        if not release.get("sha256"):
            raise HTTPException(
                409,
                "Für diese Datei ist keine Prüfsumme veröffentlicht. "
                "Erzwinge den Download nur, wenn du der Quelle vertraust.",
            )
        raise HTTPException(409, "Download konnte nicht eingereiht werden.")
    return {"ok": True, "status": "queued"}


@router.post("/admin/releases/{release_id}/retry", dependencies=[Depends(require_admin_api)])
async def admin_retry(request: Request, release_id: int, body: DownloadRequest | None = None):
    return await admin_download(request, release_id, body)


@router.delete("/admin/releases/{release_id}/file", dependencies=[Depends(require_admin_api)])
async def admin_remove_file(request: Request, release_id: int):
    store = request.app.state.store
    release = store.get_release(release_id)
    if not release:
        raise HTTPException(404, "Release nicht gefunden")
    local = release.get("local_path")
    if local:
        data_dir = request.app.state.settings.data_dir.resolve()
        path = (data_dir / local).resolve()
        try:
            path.relative_to(data_dir)
        except ValueError:
            raise HTTPException(400, "Ungültiger Pfad") from None
        path.unlink(missing_ok=True)
    store.update_release(
        release_id,
        status="remote",
        local_path=None,
        verified=0,
        bytes_done=0,
        downloaded_at=None,
    )
    store.log("info", f"Lokale Kopie entfernt: {release['filename']}", release["system_id"])
    return {"ok": True}


@router.get("/admin/status", dependencies=[Depends(require_admin_api)])
async def admin_status(request: Request):
    store = request.app.state.store
    data = build_summary(store)
    data["running"] = request.app.state.sync.running
    data["queued"] = request.app.state.downloads.queued_count
    data["active"] = store.active_downloads()
    data["failed"] = store.failed_releases(20)
    return data
