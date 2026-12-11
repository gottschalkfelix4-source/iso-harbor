import asyncio
import hashlib
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import httpx
import pytest

from app.catalog import load_catalog
from app.config import Settings
from app.downloads import DownloadManager
from app.store import Store

PAYLOADS = {
    "/success.iso": b"A" * 300_000,
    "/resume.iso": b"B" * 500_000,
    "/bad.iso": b"C" * 200_000,
}


class RangeHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        payload = PAYLOADS.get(path)
        if payload is None:
            self.send_error(404)
            return
        start = 0
        end = len(payload) - 1
        status = 200
        range_header = self.headers.get("Range")
        if range_header and range_header.startswith("bytes="):
            raw_start, _, raw_end = range_header[6:].partition("-")
            start = int(raw_start or 0)
            end = int(raw_end) if raw_end else end
            end = min(end, len(payload) - 1)
            status = 206
        body = payload[start : end + 1]
        self.send_response(status)
        self.send_header("Content-Type", "application/octet-stream")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Accept-Ranges", "bytes")
        if status == 206:
            self.send_header("Content-Range", f"bytes {start}-{end}/{len(payload)}")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


@pytest.fixture(scope="module")
def server_url():
    server = ThreadingHTTPServer(("127.0.0.1", 0), RangeHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}"
    finally:
        server.shutdown()
        server.server_close()


def make_settings(tmp_path: Path) -> Settings:
    return Settings(
        data_dir=tmp_path,
        catalog_dir=Path(__file__).resolve().parent.parent / "catalog" / "systems",
        admin_password="test",
        admin_password_generated=False,
        session_secret="secret",
        sync_interval_hours=6,
        sync_on_startup=False,
        scheduler_enabled=False,
        download_workers=1,
        min_free_gb=0,
        require_checksum=True,
        user_agent="ISO-Harbor-tests",
        github_token=None,
        http_timeout=10,
        secure_cookies=False,
        max_sync_concurrency=1,
        public_url="http://test",
    )


def add_release(
    store: Store,
    filename: str,
    url: str,
    payload: bytes,
    sha: str | None = None,
    *,
    version: str = "9.9",
    checksum_optional: bool = False,
    downloadable: bool = True,
):
    release_id, _, _ = store.upsert_release(
        {
            "system_id": "alpine",
            "channel": "stable",
            "version": version,
            "variant": "standard",
            "arch": "x86_64",
            "filename": filename,
            "url": url,
            "size": len(payload),
            "sha256": sha if sha is not None else hashlib.sha256(payload).hexdigest(),
            "checksum_url": None,
            "released_at": None,
            "checksum_optional": checksum_optional,
            "downloadable": downloadable,
        }
    )
    return release_id


async def wait_for_status(store: Store, release_id: int, timeout: float = 15.0):
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    while loop.time() < deadline:
        row = store.get_release(release_id)
        if row["status"] in {"ready", "error"}:
            return row
        await asyncio.sleep(0.05)
    raise AssertionError(f"Timeout, Status: {store.get_release(release_id)['status']}")


@pytest.mark.asyncio
async def test_download_success_and_verify(tmp_path: Path, server_url: str):
    settings = make_settings(tmp_path)
    catalog = load_catalog(settings.catalog_dir)
    store = Store(tmp_path / "db.sqlite")
    store.init()
    store.seed_systems({"alpine": "x86_64"})
    release_id = add_release(
        store, "success.iso", f"{server_url}/success.iso", PAYLOADS["/success.iso"]
    )

    async with httpx.AsyncClient() as client:
        manager = DownloadManager(store, catalog, settings, client)
        await manager.start()
        try:
            assert manager.enqueue(release_id) is True
            row = await wait_for_status(store, release_id)
        finally:
            await manager.stop()

    assert row["status"] == "ready"
    assert row["verified"] == 1
    assert row["bytes_done"] == len(PAYLOADS["/success.iso"])
    path = tmp_path / row["local_path"]
    assert path.read_bytes() == PAYLOADS["/success.iso"]


@pytest.mark.asyncio
async def test_download_resumes_partial_file(tmp_path: Path, server_url: str):
    settings = make_settings(tmp_path)
    catalog = load_catalog(settings.catalog_dir)
    store = Store(tmp_path / "db.sqlite")
    store.init()
    store.seed_systems({"alpine": "x86_64"})
    payload = PAYLOADS["/resume.iso"]
    release_id = add_release(store, "resume.iso", f"{server_url}/resume.iso", payload)

    async with httpx.AsyncClient() as client:
        manager = DownloadManager(store, catalog, settings, client)
        row = store.get_release(release_id)
        part = manager._target_path(row).with_name("resume.iso.part")
        part.parent.mkdir(parents=True, exist_ok=True)
        part.write_bytes(payload[:200_000])
        store.update_release(release_id, bytes_done=200_000)

        await manager.start()
        try:
            assert manager.enqueue(release_id) is True
            row = await wait_for_status(store, release_id)
        finally:
            await manager.stop()

    assert row["status"] == "ready"
    assert (tmp_path / row["local_path"]).read_bytes() == payload


@pytest.mark.asyncio
async def test_checksum_mismatch_is_rejected(tmp_path: Path, server_url: str):
    settings = make_settings(tmp_path)
    catalog = load_catalog(settings.catalog_dir)
    store = Store(tmp_path / "db.sqlite")
    store.init()
    store.seed_systems({"alpine": "x86_64"})
    release_id = add_release(
        store,
        "bad.iso",
        f"{server_url}/bad.iso",
        PAYLOADS["/bad.iso"],
        sha="0" * 64,
    )

    async with httpx.AsyncClient() as client:
        manager = DownloadManager(store, catalog, settings, client)
        await manager.start()
        try:
            assert manager.enqueue(release_id) is True
            row = await wait_for_status(store, release_id)
        finally:
            await manager.stop()

    assert row["status"] == "error"
    assert "Prüfsumme" in row["error"]
    assert not (tmp_path / "isos/alpine/stable/standard/x86_64/bad.iso").exists()
    assert not (tmp_path / "isos/alpine/stable/standard/x86_64/bad.iso.part").exists()


@pytest.mark.asyncio
async def test_missing_checksum_blocks_automatic_download(tmp_path: Path, server_url: str):
    settings = make_settings(tmp_path)
    catalog = load_catalog(settings.catalog_dir)
    store = Store(tmp_path / "db.sqlite")
    store.init()
    store.seed_systems({"alpine": "x86_64"})
    release_id = add_release(
        store,
        "bad.iso",
        f"{server_url}/bad.iso",
        PAYLOADS["/bad.iso"],
    )
    store.update_release(release_id, sha256=None)

    async with httpx.AsyncClient() as client:
        manager = DownloadManager(store, catalog, settings, client)
        assert manager.enqueue(release_id) is False
        assert store.get_release(release_id)["status"] == "remote"
        assert manager.enqueue(release_id, force=True) is True
        await manager.start()
        try:
            row = await wait_for_status(store, release_id)
        finally:
            await manager.stop()
    assert row["status"] == "ready"
    assert row["verified"] == 0


@pytest.mark.asyncio
async def test_checksum_optional_downloads_unverified(tmp_path: Path, server_url: str):
    settings = make_settings(tmp_path)
    catalog = load_catalog(settings.catalog_dir)
    store = Store(tmp_path / "db.sqlite")
    store.init()
    store.seed_systems({"alpine": "x86_64"})
    payload = PAYLOADS["/bad.iso"]
    release_id = add_release(
        store,
        "optional.iso",
        f"{server_url}/bad.iso",
        payload,
        sha=None,
        checksum_optional=True,
    )
    store.update_release(release_id, sha256=None)

    async with httpx.AsyncClient() as client:
        manager = DownloadManager(store, catalog, settings, client)
        await manager.start()
        try:
            assert manager.enqueue(release_id) is True
            row = await wait_for_status(store, release_id)
        finally:
            await manager.stop()

    assert row["status"] == "ready"
    assert row["verified"] == 0


def test_link_only_release_cannot_be_queued(tmp_path: Path, server_url: str):
    settings = make_settings(tmp_path)
    catalog = load_catalog(settings.catalog_dir)
    store = Store(tmp_path / "db.sqlite")
    store.init()
    store.seed_systems({"alpine": "x86_64"})
    release_id = add_release(
        store,
        "page.iso",
        "https://example.test/download-page",
        b"",
        sha=None,
        downloadable=False,
    )
    store.update_release(release_id, sha256=None)

    manager = DownloadManager(store, catalog, settings, None)
    assert manager.enqueue(release_id) is False
    assert store.get_release(release_id)["status"] == "remote"


def test_retention_removes_old_versions(tmp_path: Path):
    settings = make_settings(tmp_path)
    catalog = load_catalog(settings.catalog_dir)
    store = Store(tmp_path / "db.sqlite")
    store.init()
    store.seed_systems({"alpine": "x86_64"})
    store.update_state("alpine", keep_versions=1)

    payload = b"x"
    rows = {}
    for version in ("1.0", "2.0"):
        filename = f"app-{version}.iso"
        release_id = add_release(
            store,
            filename,
            f"https://example.test/{filename}",
            payload,
            version=version,
        )
        relative = f"isos/alpine/stable/standard/x86_64/{filename}"
        path = tmp_path / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(payload)
        store.update_release(
            release_id,
            status="ready",
            verified=1,
            local_path=relative,
        )
        rows[version] = release_id

    async def run():
        async with httpx.AsyncClient() as client:
            return DownloadManager(store, catalog, settings, client)

    manager = asyncio.run(run())
    removed = manager.enforce_keep("alpine", 1)
    assert removed == 1
    assert store.get_release(rows["1.0"])["status"] == "remote"
    assert store.get_release(rows["2.0"])["status"] == "ready"
    assert not (tmp_path / "isos/alpine/stable/standard/x86_64/app-1.0.iso").exists()
    assert (tmp_path / "isos/alpine/stable/standard/x86_64/app-2.0.iso").exists()
