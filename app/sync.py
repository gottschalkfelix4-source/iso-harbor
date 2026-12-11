from __future__ import annotations

import asyncio
import json
import logging
from typing import Any

import httpx

from .catalog import System
from .checksums import parse_checksum
from .config import Settings
from .resolvers import Candidate, resolve_system
from .store import Store, utcnow

log = logging.getLogger("isoharbor.sync")


class SyncManager:
    def __init__(
        self,
        store: Store,
        systems: dict[str, System],
        settings: Settings,
        client: httpx.AsyncClient,
        downloads,
    ):
        self.store = store
        self.systems = systems
        self.settings = settings
        self.client = client
        self.downloads = downloads
        self._all_lock = asyncio.Lock()
        self._system_locks: dict[str, asyncio.Lock] = {}
        self._task: asyncio.Task | None = None
        self._checksum_cache: dict[str, str] = {}

    @property
    def running(self) -> bool:
        return self._all_lock.locked() or any(lock.locked() for lock in self._system_locks.values())

    def _system_lock(self, system_id: str) -> asyncio.Lock:
        lock = self._system_locks.get(system_id)
        if lock is None:
            lock = asyncio.Lock()
            self._system_locks[system_id] = lock
        return lock

    # -- public entry points -----------------------------------------
    def start_sync_all(self, trigger: str = "manual") -> bool:
        if self._task and not self._task.done():
            return False
        self._task = asyncio.create_task(self.sync_all(trigger), name="sync-all")
        return True

    async def sync_all(self, trigger: str = "manual") -> dict[str, Any]:
        async with self._all_lock:
            started = utcnow()
            self._checksum_cache.clear()
            self.store.set_meta("sync_status", "running")
            self.store.set_meta("sync_started_at", started)
            self.store.log("info", f"Synchronisierung gestartet ({trigger}).")
            semaphore = asyncio.Semaphore(self.settings.max_sync_concurrency)
            systems = list(self.systems.values())
            raw_results = await asyncio.gather(
                *(self._sync_one(system, semaphore) for system in systems),
                return_exceptions=True,
            )
            results: list[dict[str, Any]] = []
            for system, result in zip(systems, raw_results):
                if isinstance(result, BaseException):
                    message = f"{system.name}: interner Fehler: {result}"
                    log.error("Sync für %s fehlgeschlagen: %r", system.id, result)
                    self.store.update_state(
                        system.id, last_sync_at=utcnow(), last_sync_error=message[:2000]
                    )
                    self.store.log("error", message, system.id)
                    results.append(
                        {"system_id": system.id, "new": 0, "updated": 0, "error": message}
                    )
                else:
                    results.append(result)
            summary = {
                "systems": len(results),
                "new": sum(item.get("new", 0) for item in results),
                "updated": sum(item.get("updated", 0) for item in results),
                "errors": sum(1 for item in results if item.get("error")),
                "started_at": started,
                "finished_at": utcnow(),
                "trigger": trigger,
            }
            status = (
                "error"
                if summary["errors"] == summary["systems"]
                else ("partial" if summary["errors"] else "ok")
            )
            self.store.set_meta("sync_status", status)
            self.store.set_meta("last_sync_at", summary["finished_at"])
            self.store.set_meta("last_sync_summary", json.dumps(summary))
            self.store.log(
                "info" if status == "ok" else "warn",
                "Synchronisierung beendet: "
                f"{summary['new']} neu, {summary['updated']} aktualisiert, "
                f"{summary['errors']} System(e) mit Fehlern.",
            )
            return summary

    async def sync_one(self, system_id: str, trigger: str = "manual") -> dict[str, Any]:
        system = self.systems.get(system_id)
        if not system:
            raise KeyError(system_id)
        self._checksum_cache.clear()
        result = await self._sync_one(system)
        if not self._all_lock.locked():
            self.store.set_meta("last_sync_at", utcnow())
        return result

    # -- internals ----------------------------------------------------
    async def _fetch_checksum(self, candidate: Candidate) -> None:
        if candidate.sha256:
            return
        for url in candidate.checksum_urls:
            try:
                text = self._checksum_cache.get(url)
                if text is None:
                    response = await self.client.get(url, timeout=self.settings.http_timeout)
                    if response.status_code == 404:
                        continue
                    response.raise_for_status()
                    text = response.text
                    self._checksum_cache[url] = text
                digest = parse_checksum(text, candidate.filename)
                if digest:
                    candidate.sha256 = digest
                    candidate.checksum_url = url
                    return
            except (httpx.HTTPError, UnicodeError) as exc:
                log.debug("Checksumme %s nicht lesbar: %s", url, exc)
        log.debug("Keine Prüfsumme gefunden für %s", candidate.filename)

    def _selected_downloads(self, system: System, state: dict[str, Any]):
        variants = json.loads(state.get("variants") or "[]")
        arches = json.loads(state.get("arches") or "[]")
        channels = json.loads(state.get("channels") or "[]")
        if not variants:
            variants = [system.main_variant.id]
        if not arches:
            arches = [system.arches[0].id]
        if not channels:
            channels = [channel.id for channel in system.default_channels]
        return channels, variants, arches

    def queue_latest(self, system: System) -> int:
        state = self.store.get_state(system.id)
        if not state or not state["followed"] or not state.get("auto_download"):
            return 0
        channels, variants, arches = self._selected_downloads(system, state)
        rows = self.store.queueable_latest(system.id, channels, variants, arches)
        queued = 0
        for row in rows:
            if not row.get("downloadable", 1):
                log.debug("%s: %s ist nur ein offizieller Link", system.id, row["filename"])
                continue
            if (
                self.settings.require_checksum
                and not row.get("sha256")
                and not row.get("checksum_optional")
            ):
                log.debug(
                    "%s: %s hat keine Prüfsumme, wird nicht automatisch geladen",
                    system.id,
                    row["filename"],
                )
                continue
            if self.downloads.enqueue(row["id"]):
                queued += 1
        if queued:
            self.store.log(
                "info",
                f"{queued} neue Datei(en) zum Download eingereiht.",
                system.id,
            )
        return queued

    async def _sync_one(
        self, system: System, semaphore: asyncio.Semaphore | None = None
    ) -> dict[str, Any]:
        if semaphore is not None:
            async with semaphore, self._system_lock(system.id):
                return await self._sync_one_locked(system)
        async with self._system_lock(system.id):
            return await self._sync_one_locked(system)

    async def _sync_one_locked(self, system: System) -> dict[str, Any]:
        existing = self.store.existing_releases(system.id)
        try:
            candidates, errors = await resolve_system(
                self.client,
                system,
                timeout=self.settings.http_timeout,
                github_token=self.settings.github_token,
            )
        except Exception as exc:  # noqa: BLE001
            message = f"{system.name}: {exc}"
            self.store.update_state(system.id, last_sync_at=utcnow(), last_sync_error=message)
            self.store.log("error", message, system.id)
            return {"system_id": system.id, "new": 0, "updated": 0, "error": message}

        if not candidates and errors:
            message = "; ".join(errors)[:2000]
            self.store.update_state(system.id, last_sync_at=utcnow(), last_sync_error=message)
            self.store.log("error", f"{system.name}: {message}", system.id)
            return {"system_id": system.id, "new": 0, "updated": 0, "error": message}

        if not candidates:
            message = "Keine passenden Dateien in den offiziellen Quellen gefunden."
            self.store.update_state(system.id, last_sync_at=utcnow(), last_sync_error=message)
            self.store.log("warn", f"{system.name}: {message}", system.id)
            return {"system_id": system.id, "new": 0, "updated": 0, "error": message}

        checksum_semaphore = asyncio.Semaphore(6)

        async def prepare(candidate: Candidate, existing_row: dict[str, Any] | None):
            if (
                existing_row
                and existing_row.get("sha256")
                and existing_row.get("status") != "error"
            ):
                candidate.sha256 = existing_row["sha256"]
                candidate.checksum_url = existing_row.get("checksum_url")
                return
            if not candidate.sha256 and candidate.checksum_urls:
                async with checksum_semaphore:
                    await self._fetch_checksum(candidate)

        await asyncio.gather(
            *(
                prepare(
                    candidate,
                    existing.get(
                        (candidate.channel, candidate.variant, candidate.arch, candidate.filename)
                    ),
                )
                for candidate in candidates
            )
        )

        new_count = 0
        updated_count = 0
        hash_changed = 0
        for candidate in candidates:
            existing_row = existing.get(
                (candidate.channel, candidate.variant, candidate.arch, candidate.filename)
            )
            _, created, changed = self.store.upsert_release(
                {
                    "system_id": candidate.system_id,
                    "channel": candidate.channel,
                    "version": candidate.version,
                    "sort_version": candidate.sort_version,
                    "variant": candidate.variant,
                    "arch": candidate.arch,
                    "filename": candidate.filename,
                    "url": candidate.url,
                    "size": candidate.size,
                    "sha256": candidate.sha256,
                    "checksum_url": candidate.checksum_url,
                    "released_at": candidate.released_at,
                    "downloadable": candidate.downloadable,
                    "checksum_optional": candidate.checksum_optional,
                }
            )
            if created:
                new_count += 1
            else:
                updated_count += 1
            if changed:
                hash_changed += 1
                if existing_row and existing_row.get("local_path"):
                    data_dir = self.settings.data_dir.resolve()
                    stale = (data_dir / existing_row["local_path"]).resolve()
                    try:
                        stale.relative_to(data_dir)
                    except ValueError:
                        pass
                    else:
                        stale.unlink(missing_ok=True)
                        self.store.update_release(
                            existing_row["id"],
                            local_path=None,
                            downloaded_at=None,
                        )

        self.store.mark_latest(system.id)
        error_text = "; ".join(errors)[:2000] if errors else None
        self.store.update_state(
            system.id,
            last_sync_at=utcnow(),
            last_sync_error=error_text,
        )
        if new_count:
            self.store.log(
                "info",
                f"{new_count} neue(s) Release(s) gefunden ({len(candidates)} Dateien geprüft).",
                system.id,
            )
        if hash_changed:
            self.store.log(
                "warn",
                f"{hash_changed} Datei(en) wurden upstream ersetzt (gleicher Name, neue Prüfsumme).",
                system.id,
            )
        for message in errors:
            self.store.log("warn", message, system.id)

        self.queue_latest(system)
        return {
            "system_id": system.id,
            "new": new_count,
            "updated": updated_count,
            "error": error_text,
        }
