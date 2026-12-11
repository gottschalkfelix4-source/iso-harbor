from __future__ import annotations

import asyncio
import logging
import os
import re
import shutil
from pathlib import Path
from typing import Any

import httpx

from .catalog import System
from .checksums import sha256_file
from .config import Settings
from .store import Store, utcnow

log = logging.getLogger("isoharbor.downloads")

_SAFE = re.compile(r"[^A-Za-z0-9._+~-]+")


def safe_component(value: str) -> str:
    cleaned = _SAFE.sub("_", value).strip("._")
    return cleaned or "download"


def human_size(value: int | None) -> str:
    if not value:
        return "–"
    size = float(value)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if size < 1024 or unit == "TB":
            return f"{size:.1f} {unit}" if unit != "B" else f"{int(size)} B"
        size /= 1024
    return f"{size:.1f} TB"


class DownloadManager:
    def __init__(
        self,
        store: Store,
        systems: dict[str, System],
        settings: Settings,
        client: httpx.AsyncClient,
    ):
        self.store = store
        self.systems = systems
        self.settings = settings
        self.client = client
        self.queue: asyncio.Queue[int] = asyncio.Queue()
        self._queued: set[int] = set()
        self._workers: list[asyncio.Task] = []
        self._stopping = False

    async def start(self) -> None:
        for index in range(self.settings.download_workers):
            self._workers.append(
                asyncio.create_task(self._worker(index), name=f"download-worker-{index}")
            )
        for release_id in self.store.resume_pending():
            release = self.store.get_release(release_id)
            self.enqueue(
                release_id,
                automatic=True,
                force=bool(release and release.get("force_unverified")),
            )

    async def stop(self) -> None:
        self._stopping = True
        for worker in self._workers:
            worker.cancel()
        if self._workers:
            await asyncio.gather(*self._workers, return_exceptions=True)
        self._workers.clear()

    @property
    def queued_count(self) -> int:
        return len(self._queued)

    def is_pending(self, release_id: int) -> bool:
        return release_id in self._queued

    def enqueue(self, release_id: int, *, automatic: bool = False, force: bool = False) -> bool:
        release = self.store.get_release(release_id)
        if not release:
            return False
        if not release.get("downloadable", 1):
            return False
        if release["status"] in {"ready", "downloading", "verifying"}:
            return False
        if release_id in self._queued:
            return False
        allow_unverified = bool(release.get("force_unverified")) or bool(
            release.get("checksum_optional")
        )
        if (
            self.settings.require_checksum
            and not release.get("sha256")
            and not force
            and not allow_unverified
        ):
            return False
        self.store.update_release(
            release_id,
            status="queued",
            error=None,
            force_unverified=1 if (force or allow_unverified) and not release.get("sha256") else 0,
            **({"attempts": 0} if force else {}),
        )
        self._queued.add(release_id)
        self.queue.put_nowait(release_id)
        if not automatic:
            self.store.log(
                "info",
                f"Download eingereiht: {release['filename']}",
                release["system_id"],
            )
        return True

    async def _worker(self, index: int) -> None:
        log.debug("Download-Worker %s gestartet", index)
        while not self._stopping:
            release_id = await self.queue.get()
            try:
                await self._download(release_id)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                log.exception("Download %s fehlgeschlagen", release_id)
                release = self.store.get_release(release_id)
                attempts = int(release.get("attempts") or 0) + 1 if release else 1
                self.store.update_release(
                    release_id,
                    status="error",
                    error=str(exc)[:1000],
                    attempts=attempts,
                )
                if release:
                    self.store.log(
                        "error",
                        f"Download fehlgeschlagen: {release['filename']}: {exc}",
                        release["system_id"],
                    )
            finally:
                self._queued.discard(release_id)
                self.queue.task_done()

    def _target_path(self, release: dict[str, Any]) -> Path:
        return (
            self.settings.data_dir
            / "isos"
            / safe_component(release["system_id"])
            / safe_component(release["channel"])
            / safe_component(release["variant"])
            / safe_component(release["arch"])
            / safe_component(release["filename"])
        )

    def _local_path(self, path: Path) -> str:
        return path.relative_to(self.settings.data_dir).as_posix()

    def _check_disk_space(self, needed: int | None) -> None:
        free = shutil.disk_usage(self.settings.data_dir).free
        reserve = int(self.settings.min_free_gb * 1024**3)
        if needed and free < needed + reserve:
            raise RuntimeError(
                f"Nicht genug Speicherplatz: {human_size(needed)} benötigt, "
                f"{human_size(free)} frei (Reserve {human_size(reserve)})."
            )
        if free < reserve:
            raise RuntimeError(
                f"Speicherplatz-Reserve unterschritten: nur {human_size(free)} frei."
            )

    async def _download(self, release_id: int) -> None:
        release = self.store.get_release(release_id)
        if not release:
            return
        if not release.get("downloadable", 1):
            raise RuntimeError(
                "Für diesen Eintrag gibt es keine direkte Datei, nur eine offizielle Seite."
            )
        system = self.systems.get(release["system_id"])
        if not system:
            self.store.update_release(release_id, status="error", error="System nicht im Katalog")
            return

        target = self._target_path(release)
        target.parent.mkdir(parents=True, exist_ok=True)
        part = target.with_name(target.name + ".part")

        if release["status"] == "ready" and target.exists():
            return

        # Recover a finished file whose database update was interrupted.
        if target.exists() and not part.exists():
            if release.get("sha256"):
                digest = await asyncio.to_thread(sha256_file, target)
                if digest == release["sha256"].lower():
                    self._finish(release_id, release, target, verified=True)
                    return
                target.unlink(missing_ok=True)
            else:
                target.unlink(missing_ok=True)

        self._check_disk_space(release.get("size"))

        resume_at = part.stat().st_size if part.exists() else 0
        if release.get("size") and resume_at > int(release["size"]):
            part.unlink(missing_ok=True)
            resume_at = 0

        self.store.update_release(
            release_id,
            status="downloading",
            bytes_done=resume_at,
            error=None,
        )

        headers: dict[str, str] = {}
        if resume_at:
            headers["Range"] = f"bytes={resume_at}-"

        timeout = httpx.Timeout(
            connect=20.0,
            read=120.0,
            write=60.0,
            pool=30.0,
        )

        total: int | None = int(release["size"]) if release.get("size") else None
        downloaded = resume_at
        last_update = 0.0
        loop = asyncio.get_running_loop()

        try:
            async with self.client.stream(
                "GET",
                release["url"],
                headers=headers,
                timeout=timeout,
                follow_redirects=True,
            ) as response:
                if response.status_code == 416 and resume_at:
                    # The source says our part is already complete.
                    total = resume_at
                else:
                    response.raise_for_status()
                    mode = "ab" if response.status_code == 206 and resume_at else "wb"
                    if response.status_code == 200 and resume_at:
                        # Server ignored the range request; start over.
                        resume_at = 0
                        downloaded = 0
                        mode = "wb"

                    content_range = response.headers.get("Content-Range", "")
                    if "/" in content_range:
                        try:
                            total = int(content_range.rsplit("/", 1)[-1])
                        except ValueError:
                            pass
                    elif response.headers.get("Content-Length"):
                        try:
                            length = int(response.headers["Content-Length"])
                            total = length + (resume_at if response.status_code == 206 else 0)
                        except ValueError:
                            pass

                    next_disk_check = downloaded + 128 * 1024 * 1024
                    self.store.update_release(release_id, size=total, bytes_done=downloaded)
                    with part.open(mode) as handle:
                        async for chunk in response.aiter_bytes(1024 * 1024):
                            if not chunk:
                                continue
                            handle.write(chunk)
                            downloaded += len(chunk)
                            if downloaded >= next_disk_check:
                                self._check_disk_space(None)
                                next_disk_check = downloaded + 128 * 1024 * 1024
                            now = loop.time()
                            if now - last_update > 1.5:
                                last_update = now
                                self.store.update_release(
                                    release_id,
                                    bytes_done=downloaded,
                                    size=total,
                                )
                        handle.flush()
                        os.fsync(handle.fileno())
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code == 404:
                raise RuntimeError("Quelle nicht erreichbar (HTTP 404)") from exc
            raise RuntimeError(f"Quelle antwortet mit HTTP {exc.response.status_code}") from exc
        except httpx.HTTPError as exc:
            raise RuntimeError(f"Netzwerkfehler: {exc}") from exc

        actual_size = part.stat().st_size
        if total and actual_size != total:
            raise RuntimeError(
                f"Download unvollständig: {human_size(actual_size)} von {human_size(total)}"
            )

        verified = False
        if release.get("sha256"):
            self.store.update_release(release_id, status="verifying", bytes_done=actual_size)
            digest = await asyncio.to_thread(sha256_file, part)
            if digest.lower() != release["sha256"].lower():
                part.unlink(missing_ok=True)
                raise RuntimeError(
                    f"Prüfsumme stimmt nicht (erwartet {release['sha256'][:16]}…, "
                    f"erhalten {digest[:16]}…)"
                )
            verified = True
        elif (
            self.settings.require_checksum
            and not release.get("force_unverified")
            and not release.get("checksum_optional")
        ):
            part.unlink(missing_ok=True)
            raise RuntimeError(
                "Für diese Datei ist keine SHA-256-Prüfsumme veröffentlicht; "
                "Download wurde nicht übernommen."
            )

        os.replace(part, target)
        self._finish(release_id, release, target, verified=verified, size=actual_size)
        self.store.log(
            "info",
            f"Fertig: {release['filename']} ({human_size(actual_size)}"
            f"{', Prüfsumme OK' if verified else ', ungeprüft'})",
            release["system_id"],
        )
        self.enforce_keep(release["system_id"])

    def _finish(
        self,
        release_id: int,
        release: dict[str, Any],
        target: Path,
        *,
        verified: bool,
        size: int | None = None,
    ) -> None:
        actual_size = size or target.stat().st_size
        self.store.update_release(
            release_id,
            status="ready",
            local_path=self._local_path(target),
            size=actual_size,
            bytes_done=actual_size,
            verified=1 if verified else 0,
            downloaded_at=utcnow(),
            error=None,
            attempts=0,
            force_unverified=0,
        )

    def enforce_keep(self, system_id: str, keep_override: int | None = None) -> int:
        system = self.systems.get(system_id)
        if not system:
            return 0
        state = self.store.get_state(system_id) or {}
        keep = max(
            1, int(keep_override if keep_override is not None else state.get("keep_versions") or 1)
        )
        rows = self.store.releases_for_system(system_id)
        groups: dict[tuple[str, str, str], list[dict[str, Any]]] = {}
        for row in rows:
            if row["status"] == "ready":
                groups.setdefault((row["channel"], row["variant"], row["arch"]), []).append(row)
        removed = 0
        for group_rows in groups.values():
            from .versions import version_key

            group_rows.sort(
                key=lambda row: (
                    version_key(row.get("sort_version") or row["version"]),
                    row.get("downloaded_at") or "",
                    row["id"],
                ),
                reverse=True,
            )
            for old in group_rows[keep:]:
                local = old.get("local_path")
                if local:
                    path = (self.settings.data_dir / local).resolve()
                    try:
                        path.relative_to(self.settings.data_dir.resolve())
                    except ValueError:
                        continue
                    path.unlink(missing_ok=True)
                self.store.update_release(
                    old["id"],
                    status="remote",
                    local_path=None,
                    verified=0,
                    bytes_done=0,
                    downloaded_at=None,
                )
                removed += 1
                self.store.log(
                    "info",
                    f"Alte lokale Kopie entfernt (Aufbewahrung: {keep}): {old['filename']}",
                    system_id,
                )
        return removed
