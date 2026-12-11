from pathlib import Path

from app.store import Store


def make_store(tmp_path: Path) -> Store:
    store = Store(tmp_path / "test.db")
    store.init()
    store.seed_systems({"demo": "x86_64"})
    return store


def release(version: str, filename: str, **overrides):
    data = {
        "system_id": "demo",
        "channel": "stable",
        "version": version,
        "variant": "main",
        "arch": "x86_64",
        "filename": filename,
        "url": f"https://example.test/{filename}",
        "size": 100,
        "sha256": (version.replace(".", "") * 64)[:64],
        "checksum_url": "https://example.test/SHA256SUMS",
        "released_at": None,
    }
    data.update(overrides)
    return data


def test_upsert_preserves_learned_metadata(tmp_path: Path):
    store = make_store(tmp_path)
    release_id, created, changed = store.upsert_release(release("1.0", "app-1.0.iso"))
    assert created is True
    assert changed is False
    store.update_release(release_id, status="ready", size=999, local_path="isos/x.iso")

    same_id, created, changed = store.upsert_release(
        release("1.0", "app-1.0.iso", size=None, sha256=None)
    )
    assert same_id == release_id
    assert created is False
    assert changed is False
    row = store.get_release(release_id)
    assert row["size"] == 999
    assert row["status"] == "ready"
    assert row["sha256"] is not None


def test_changed_hash_invalidates_ready_file(tmp_path: Path):
    store = make_store(tmp_path)
    release_id, _, _ = store.upsert_release(release("1.0", "app-1.0.iso"))
    store.update_release(release_id, status="ready", verified=1, local_path="isos/x.iso")
    _, _, changed = store.upsert_release(release("1.0", "app-1.0.iso", sha256="f" * 64))
    assert changed is True
    row = store.get_release(release_id)
    assert row["status"] == "remote"
    assert row["verified"] == 0


def test_mark_latest_per_group(tmp_path: Path):
    store = make_store(tmp_path)
    old, _, _ = store.upsert_release(release("1.0", "app-1.0.iso"))
    new, _, _ = store.upsert_release(release("2.0", "app-2.0.iso"))
    other, _, _ = store.upsert_release(release("1.5", "app-1.5.iso", variant="other"))
    store.mark_latest("demo")
    latest = {row["id"] for row in store.latest_releases()}
    assert latest == {new, other}
    assert old not in latest
    assert store.stats()["latest"] == 2


def test_state_and_queue_selection(tmp_path: Path):
    store = make_store(tmp_path)
    store.update_state(
        "demo",
        followed=1,
        auto_download=1,
        variants=["main"],
        channels=["stable"],
        arches=["x86_64"],
    )
    row, _, _ = store.upsert_release(release("2.0", "app-2.0.iso"))
    store.mark_latest("demo")
    queueable = store.queueable_latest("demo", ["stable"], ["main"], ["x86_64"])
    assert [item["id"] for item in queueable] == [row]
    assert store.get_state("demo")["followed"] == 1


def test_events_are_recorded(tmp_path: Path):
    store = make_store(tmp_path)
    store.log("info", "hello", "demo")
    store.log("error", "bad", "demo")
    events = store.events(10)
    assert [event["level"] for event in events] == ["error", "info"]
    assert store.events(10, system_id="demo")[0]["message"] == "bad"
