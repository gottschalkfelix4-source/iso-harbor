import asyncio
from pathlib import Path

import pytest

from app.catalog import load_catalog
from app.config import Settings
from app.resolvers import resolve_system
from app.store import Store
from app.sync import SyncManager

CATALOG = Path(__file__).resolve().parent.parent / "catalog" / "systems"


def make_settings(tmp_path: Path) -> Settings:
    return Settings(
        data_dir=tmp_path,
        catalog_dir=CATALOG,
        admin_password="test",
        admin_password_generated=False,
        session_secret="secret",
        sync_interval_hours=6,
        sync_on_startup=False,
        scheduler_enabled=False,
        download_workers=1,
        min_free_gb=0,
        require_checksum=True,
        user_agent="test",
        github_token=None,
        http_timeout=10,
        secure_cookies=False,
        max_sync_concurrency=1,
        public_url="http://test",
    )


class FakeDownloads:
    def __init__(self):
        self.ids: list[int] = []

    def enqueue(self, release_id: int) -> bool:
        self.ids.append(release_id)
        return True


@pytest.mark.asyncio
async def test_windows_catalog_has_link_only_and_eval_entries():
    catalog = load_catalog(CATALOG)
    system = catalog["windows"]
    candidates, errors = await resolve_system(None, system, timeout=5)
    assert errors == []
    assert len(candidates) == 18

    client = {c.version: c for c in candidates if c.variant == "client"}
    assert set(client) >= {"NT 3.1", "NT 4.0", "XP", "Vista", "7", "8", "8.1", "10", "11"}
    assert all(not c.downloadable for c in client.values())
    assert client["11"].url.startswith("https://www.microsoft.com/")

    server = {c.version: c for c in candidates if c.variant == "server-eval"}
    assert set(server) == {"2016", "2019", "2022", "2025"}
    assert all(c.downloadable and c.checksum_optional for c in server.values())
    assert "microsoft.com" in server["2025"].url

    enterprise = {c.version: c for c in candidates if c.variant == "enterprise-eval"}
    assert set(enterprise) == {"11 LTSC", "11 26H2"}
    assert all(c.downloadable and c.checksum_optional for c in enterprise.values())


def seed_windows(store: Store):
    catalog = load_catalog(CATALOG)
    system = catalog["windows"]
    candidates, _ = asyncio.run(resolve_system(None, system, timeout=5))
    for candidate in candidates:
        store.upsert_release(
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
    store.mark_latest("windows")
    return system


def test_queue_selection_for_windows(tmp_path: Path):
    store = Store(tmp_path / "db.sqlite")
    store.init()
    store.seed_systems({"windows": "x86_64"})
    system = seed_windows(store)

    downloads = FakeDownloads()
    manager = SyncManager(
        store,
        {"windows": system},
        make_settings(tmp_path),
        None,
        downloads,
    )

    store.update_state(
        "windows",
        followed=1,
        auto_download=1,
        variants=["client"],
        channels=["official"],
    )
    assert manager.queue_latest(system) == 0
    assert downloads.ids == []

    store.update_state("windows", variants=["server-eval"])
    assert manager.queue_latest(system) == 1
    queued = store.get_release(downloads.ids[-1])
    assert queued["version"] == "2025"
    assert queued["downloadable"] == 1
    assert queued["checksum_optional"] == 1

    store.update_state("windows", variants=["enterprise-eval"])
    assert manager.queue_latest(system) == 1
    queued = store.get_release(downloads.ids[-1])
    assert queued["version"] == "11 26H2"
