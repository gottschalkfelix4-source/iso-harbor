from pathlib import Path

from app.catalog import load_catalog
from app.config import Settings
from app.store import Store
from app.sync import SyncManager

CATALOG = Path(__file__).resolve().parent.parent / "catalog" / "systems"


class FakeDownloads:
    def __init__(self):
        self.ids: list[int] = []

    def enqueue(self, release_id: int) -> bool:
        self.ids.append(release_id)
        return True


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


def add(store: Store, variant: str, sha: str | None):
    release_id, _, _ = store.upsert_release(
        {
            "system_id": "alpine",
            "channel": "stable",
            "version": "3.25.0",
            "variant": variant,
            "arch": "x86_64",
            "filename": f"alpine-{variant}-3.25.0-x86_64.iso",
            "url": f"https://example.test/{variant}.iso",
            "size": 100,
            "sha256": sha,
            "checksum_url": None,
            "released_at": None,
        }
    )
    return release_id


def test_queue_latest_uses_main_variant_by_default(tmp_path: Path):
    store = Store(tmp_path / "db.sqlite")
    store.init()
    store.seed_systems({"alpine": "x86_64"})
    standard = add(store, "standard", "a" * 64)
    add(store, "virt", "b" * 64)
    store.mark_latest("alpine")
    store.update_state("alpine", followed=1, auto_download=1)

    downloads = FakeDownloads()
    catalog = load_catalog(CATALOG)
    manager = SyncManager(store, catalog, make_settings(tmp_path), None, downloads)
    assert manager.queue_latest(catalog["alpine"]) == 1
    assert downloads.ids == [standard]


def test_queue_latest_respects_selection_and_auto_flag(tmp_path: Path):
    store = Store(tmp_path / "db.sqlite")
    store.init()
    store.seed_systems({"alpine": "x86_64"})
    standard = add(store, "standard", "a" * 64)
    virt = add(store, "virt", "b" * 64)
    store.mark_latest("alpine")
    store.update_state(
        "alpine", followed=1, auto_download=1, variants=["virt"], channels=["stable"]
    )

    downloads = FakeDownloads()
    catalog = load_catalog(CATALOG)
    manager = SyncManager(store, catalog, make_settings(tmp_path), None, downloads)
    assert manager.queue_latest(catalog["alpine"]) == 1
    assert downloads.ids == [virt]

    store.update_state("alpine", auto_download=0)
    assert manager.queue_latest(catalog["alpine"]) == 0
    assert standard not in downloads.ids


def test_queue_latest_skips_unverified_by_default(tmp_path: Path):
    store = Store(tmp_path / "db.sqlite")
    store.init()
    store.seed_systems({"alpine": "x86_64"})
    add(store, "standard", None)
    store.mark_latest("alpine")
    store.update_state("alpine", followed=1, auto_download=1)

    downloads = FakeDownloads()
    catalog = load_catalog(CATALOG)
    manager = SyncManager(store, catalog, make_settings(tmp_path), None, downloads)
    assert manager.queue_latest(catalog["alpine"]) == 0
    assert downloads.ids == []
