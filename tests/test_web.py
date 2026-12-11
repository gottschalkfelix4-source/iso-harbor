from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app


def make_settings(tmp_path: Path) -> Settings:
    return Settings(
        data_dir=tmp_path,
        catalog_dir=Path(__file__).resolve().parent.parent / "catalog" / "systems",
        admin_password="secret-password",
        admin_password_generated=False,
        session_secret="test-session-secret",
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


@pytest.fixture()
def client(tmp_path: Path):
    app = create_app(make_settings(tmp_path))
    with TestClient(app) as test_client:
        yield test_client


def seed_ready_release(app, data_dir: Path) -> tuple[int, Path]:
    store = app.state.store
    release_id, _, _ = store.upsert_release(
        {
            "system_id": "debian",
            "channel": "stable",
            "version": "13.8.0",
            "variant": "netinst",
            "arch": "x86_64",
            "filename": "debian-13.8.0-amd64-netinst.iso",
            "url": "https://cdimage.debian.org/debian-cd/current/amd64/iso-cd/",
            "size": 16,
            "sha256": "a" * 64,
            "checksum_url": "https://cdimage.debian.org/SHA256SUMS",
            "released_at": None,
        }
    )
    store.mark_latest("debian")
    relative = "isos/debian/stable/netinst/x86_64/debian-13.8.0-amd64-netinst.iso"
    path = data_dir / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"0123456789abcdef")
    store.update_release(
        release_id,
        status="ready",
        verified=1,
        local_path=relative,
        downloaded_at="2026-12-11T10:00:00+00:00",
    )
    return release_id, path


def test_public_pages_render(client, tmp_path: Path):
    app = client.app
    release_id, _ = seed_ready_release(app, tmp_path)

    response = client.get("/")
    assert response.status_code == 200
    assert "Ein Hafen für" in response.text
    assert "Ubuntu" in response.text and "FreeBSD" in response.text

    response = client.get("/os/debian")
    assert response.status_code == 200
    assert "13.8.0" in response.text
    assert "debian-13.8.0-amd64-netinst.iso" in response.text

    response = client.get("/downloads")
    assert response.status_code == 200
    assert "debian-13.8.0-amd64-netinst.iso" in response.text

    response = client.get("/activity")
    assert response.status_code == 200

    response = client.get("/api/systems")
    assert response.status_code == 200
    systems = {item["id"]: item for item in response.json()["systems"]}
    assert systems["debian"]["latest"]["version"] == "13.8.0"
    assert systems["tails"]["latest"] is None

    response = client.get(f"/files/{release_id}")
    assert response.status_code == 200
    assert response.content == b"0123456789abcdef"
    assert response.headers["accept-ranges"] == "bytes"

    response = client.get(f"/files/{release_id}", headers={"Range": "bytes=2-5"})
    assert response.status_code == 206
    assert response.content == b"2345"
    assert response.headers["content-range"] == "bytes 2-5/16"


def test_404_page(client):
    response = client.get("/does-not-exist")
    assert response.status_code == 404
    assert "kein Schiff" in response.text
    response = client.get("/api/does-not-exist")
    assert response.status_code == 404
    assert response.json()["detail"] == "Nicht gefunden"


def test_admin_login_and_update(client):
    response = client.get("/admin", follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"].startswith("/admin/login")

    response = client.post(
        "/admin/login",
        data={"password": "wrong", "next": "/admin"},
        follow_redirects=False,
    )
    assert response.status_code == 401

    response = client.post(
        "/admin/login",
        data={"password": "secret-password", "next": "/admin"},
        follow_redirects=False,
    )
    assert response.status_code == 303
    assert response.headers["location"] == "/admin"

    response = client.get("/admin")
    assert response.status_code == 200
    assert "Steuerzentrale" in response.text

    response = client.patch(
        "/api/admin/systems/debian",
        json={"keep_versions": 3, "variants": ["netinst", "live-kde"]},
    )
    assert response.status_code == 200
    state = response.json()["state"]
    assert state["keep_versions"] == 3

    response = client.patch("/api/admin/systems/debian", json={"variants": ["does-not-exist"]})
    assert response.status_code == 400

    response = client.get("/api/admin/status")
    assert response.status_code == 200

    response = client.post("/admin/logout", follow_redirects=False)
    assert response.status_code == 303
    response = client.get("/admin", follow_redirects=False)
    assert response.status_code == 303


def test_windows_link_only_and_eval_rendering(client):
    store = client.app.state.store
    store.upsert_release(
        {
            "system_id": "windows",
            "channel": "official",
            "version": "11",
            "sort_version": "11.0",
            "variant": "client",
            "arch": "x86_64",
            "filename": "windows-11",
            "url": "https://www.microsoft.com/en-us/software-download/windows11",
            "size": None,
            "sha256": None,
            "checksum_url": None,
            "released_at": "2021-10-05",
            "downloadable": False,
        }
    )
    store.upsert_release(
        {
            "system_id": "windows",
            "channel": "official",
            "version": "2025",
            "sort_version": "2025",
            "variant": "server-eval",
            "arch": "x86_64",
            "filename": "SERVER_EVAL_x64FRE_en-us.iso",
            "url": "https://software-static.download.prss.microsoft.com/example.iso",
            "size": 100,
            "sha256": None,
            "checksum_url": None,
            "released_at": None,
            "checksum_optional": True,
        }
    )
    store.mark_latest("windows")

    response = client.get("/os/windows")
    assert response.status_code == 200
    assert "Nur offizieller Link" in response.text
    assert "Offizielle Seite" in response.text
    assert "Quelle ohne Prüfsumme" in response.text
    assert "Microsoft veröffentlicht für diese Evaluations-ISOs keine Prüfsumme" in response.text

    response = client.get("/")
    assert response.status_code == 200
    assert "Nur Link" in response.text


def test_admin_release_actions(client, tmp_path: Path):
    release_id, path = seed_ready_release(client.app, tmp_path)

    response = client.post(f"/api/admin/releases/{release_id}/download")
    assert response.status_code == 401

    client.post(
        "/admin/login",
        data={"password": "secret-password", "next": "/admin"},
        follow_redirects=False,
    )
    response = client.post(f"/api/admin/releases/{release_id}/download", json={"force": False})
    assert response.status_code == 200
    assert response.json()["status"] == "ready"

    response = client.delete(f"/api/admin/releases/{release_id}/file")
    assert response.status_code == 200
    assert not path.exists()
    row = client.app.state.store.get_release(release_id)
    assert row["status"] == "remote"


def test_health(client):
    response = client.get("/healthz")
    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "ok"
    assert payload["systems"] == 23
