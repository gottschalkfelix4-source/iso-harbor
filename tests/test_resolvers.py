import json
from pathlib import Path

import httpx
import pytest

from app.catalog import load_catalog
from app.resolvers import extract_links, resolve_system

HASH = "1" * 64


def make_system(tmp_path: Path, raw: dict, name: str = "catalog"):
    directory = tmp_path / name
    directory.mkdir()
    (directory / f"{raw['id']}.json").write_text(json.dumps(raw), encoding="utf-8")
    return load_catalog(directory)[raw["id"]]


def make_client(routes: dict[str, httpx.Response]) -> httpx.AsyncClient:
    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        for prefix, response in routes.items():
            if url == prefix or url.startswith(prefix):
                return response
        return httpx.Response(404, text=f"not mocked: {url}")

    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def base_raw(**channel) -> dict:
    return {
        "id": "demo",
        "name": "Demo",
        "category": "linux",
        "homepage": "https://example.com",
        "variants": [{"id": "main", "name": "Main", "main": True}],
        "arches": [{"id": "x86_64", "name": "x86-64"}],
        "channels": [
            {
                "id": "stable",
                "name": "Stable",
                "default": True,
                "arch": "x86_64",
                "files": [{"variant": "main", "pattern": "^app-(?P<version>[\\d.]+)-amd64\\.iso$"}],
                "checksums": [],
                **channel,
            }
        ],
    }


def test_extract_links_dedupes_and_decodes():
    html = (
        '<a href="file%20one.iso">x</a>'
        '<a href="file%20one.iso">again</a>'
        '<a href="subdir/">dir</a>'
        '<a href="?C=N&amp;O=A">sort</a>'
    )
    links = extract_links(html, "https://example.com/base/")
    assert [(link.name, link.is_dir) for link in links] == [
        ("file one.iso", False),
        ("subdir", True),
    ]


@pytest.mark.asyncio
async def test_flat_directory(tmp_path: Path):
    system = make_system(
        tmp_path,
        base_raw(
            resolver="flat_directory",
            url="https://example.test/debian/",
            checksums=["SHA256SUMS"],
        ),
    )
    client = make_client(
        {
            "https://example.test/debian/": httpx.Response(
                200,
                text=('<a href="app-4.2.1-amd64.iso">iso</a><a href="SHA256SUMS">sums</a>'),
            )
        }
    )
    async with client:
        candidates, errors = await resolve_system(client, system, timeout=5)
    assert errors == []
    assert len(candidates) == 1
    candidate = candidates[0]
    assert candidate.version == "4.2.1"
    assert candidate.filename == "app-4.2.1-amd64.iso"
    assert candidate.checksum_urls == ["https://example.test/debian/SHA256SUMS"]


@pytest.mark.asyncio
async def test_versioned_directory_uses_newest_and_correct_urls(tmp_path: Path):
    raw = base_raw(
        resolver="versioned_directory",
        index_url="https://example.test/releases/",
        version_pattern="^(?P<version>\\d+\\.\\d+)/$",
        version_from="file",
        folder="{version_dir}/",
        max_versions=1,
        checksums=["SHA256SUMS"],
    )
    system = make_system(tmp_path, raw)
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        if str(request.url) == "https://example.test/releases/":
            return httpx.Response(
                200,
                text=('<a href="1.0/">1.0</a><a href="3.0/">3.0</a><a href="2.0/">2.0</a>'),
            )
        if str(request.url) == "https://example.test/releases/3.0/":
            return httpx.Response(200, text='<a href="app-3.0-amd64.iso">iso</a>')
        return httpx.Response(404)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        candidates, errors = await resolve_system(client, system, timeout=5)
    assert errors == []
    assert [candidate.version for candidate in candidates] == ["3.0"]
    assert candidates[0].url == "https://example.test/releases/3.0/app-3.0-amd64.iso"
    assert candidates[0].checksum_urls == ["https://example.test/releases/3.0/SHA256SUMS"]
    assert "https://example.test/releases/1.0/" not in calls
    assert "https://example.test/releases/2.0/" not in calls


@pytest.mark.asyncio
async def test_page_links_and_checksum_links(tmp_path: Path):
    raw = base_raw(
        resolver="page_links",
        url="https://example.test/download/",
        allowed_domains=["mirror.example.net"],
        checksum_from_links=True,
        checksum_suffixes=[".sha256"],
    )
    system = make_system(tmp_path, raw)
    page = (
        '<a href="https://sourceforge.example.org/app-4.2-amd64.iso/download">sf</a>'
        '<a href="https://mirror.example.net/releases/app-4.2-amd64.iso">cdn</a>'
        '<a href="/checks/app-4.2-amd64.iso.sha256">sum</a>'
    )
    client = make_client({"https://example.test/download/": httpx.Response(200, text=page)})
    async with client:
        candidates, errors = await resolve_system(client, system, timeout=5)
    assert errors == []
    assert len(candidates) == 1
    candidate = candidates[0]
    assert candidate.url == "https://mirror.example.net/releases/app-4.2-amd64.iso"
    assert candidate.checksum_urls == ["https://example.test/checks/app-4.2-amd64.iso.sha256"]


@pytest.mark.asyncio
async def test_archlinux_feed(tmp_path: Path):
    raw = base_raw(
        resolver="archlinux",
        feed="https://arch.example/json/",
        mirror="https://mirror.arch.example",
        variant="main",
    )
    system = make_system(tmp_path, raw)
    feed = {
        "releases": [
            {
                "version": "2026.12.01",
                "iso_url": "/iso/2026.12.01/archlinux-2026.12.01-x86_64.iso",
                "sha256_sum": HASH,
                "release_date": "2026-12-01",
                "torrent": {"file_length": 1234},
                "available": True,
            }
        ]
    }
    client = make_client({"https://arch.example/json/": httpx.Response(200, json=feed)})
    async with client:
        candidates, errors = await resolve_system(client, system, timeout=5)
    assert errors == []
    candidate = candidates[0]
    assert candidate.version == "2026.12.01"
    assert candidate.url == (
        "https://mirror.arch.example/iso/2026.12.01/archlinux-2026.12.01-x86_64.iso"
    )
    assert candidate.sha256 == HASH
    assert candidate.size == 1234
    assert candidate.released_at == "2026-12-01"


@pytest.mark.asyncio
async def test_fedora_stable_and_testing_channels(tmp_path: Path):
    files = [{"variant": "main", "pattern": "^Fedora-Workstation-Live-.*\\.x86_64\\.iso$"}]
    raw = {
        "id": "demo",
        "name": "Demo",
        "category": "linux",
        "homepage": "https://example.com",
        "variants": [{"id": "main", "name": "Main", "main": True}],
        "arches": [{"id": "x86_64", "name": "x86-64"}],
        "channels": [
            {
                "id": "stable",
                "resolver": "fedora",
                "url": "https://fedora.example/releases.json",
                "mode": "stable",
                "arch": "x86_64",
                "feed_arch": "x86_64",
                "files": files,
                "checksums": [],
            },
            {
                "id": "testing",
                "resolver": "fedora",
                "url": "https://fedora.example/releases.json",
                "mode": "testing",
                "arch": "x86_64",
                "feed_arch": "x86_64",
                "files": files,
                "checksums": [],
            },
        ],
    }
    system = make_system(tmp_path, raw)
    feed = [
        {
            "version": "45",
            "arch": "x86_64",
            "variant": "Workstation",
            "link": "https://dl.example/releases/45/Workstation/x86_64/iso/Fedora-Workstation-Live-45-1.4.x86_64.iso",
            "sha256": HASH,
            "size": "100",
        },
        {
            "version": "45 Beta",
            "arch": "x86_64",
            "variant": "Workstation",
            "link": "https://dl.example/releases/test/45_Beta/Workstation/x86_64/iso/Fedora-Workstation-Live-45-1.4.x86_64.iso",
            "sha256": HASH,
            "size": "100",
        },
        {
            "version": "46 Beta",
            "arch": "x86_64",
            "variant": "Workstation",
            "link": "https://dl.example/releases/test/46_Beta/Workstation/x86_64/iso/Fedora-Workstation-Live-46-1.0.x86_64.iso",
            "sha256": "2" * 64,
            "size": "200",
        },
    ]
    client = make_client({"https://fedora.example/releases.json": httpx.Response(200, json=feed)})
    async with client:
        candidates, errors = await resolve_system(client, system, timeout=5)
    assert errors == []
    by_channel = {candidate.channel: candidate for candidate in candidates}
    assert by_channel["stable"].version == "45"
    assert by_channel["testing"].version == "46 Beta"


@pytest.mark.asyncio
async def test_github_releases_and_digest(tmp_path: Path):
    raw = base_raw(
        resolver="github_releases",
        repo="example/app",
        checksums=[],
    )
    raw["channels"][0]["files"] = [
        {"variant": "main", "pattern": "^app-(?P<version>[\\d.]+)-amd64\\.iso$"}
    ]
    system = make_system(tmp_path, raw)
    release = {
        "tag_name": "v1.2.3",
        "published_at": "2026-01-02T03:04:05Z",
        "draft": False,
        "prerelease": False,
        "assets": [
            {
                "name": "app-1.2.3-amd64.iso",
                "size": 4321,
                "digest": "sha256:" + HASH,
                "browser_download_url": "https://github.example/app-1.2.3-amd64.iso",
            }
        ],
    }
    client = make_client(
        {"https://api.github.com/repos/example/app/releases": httpx.Response(200, json=[release])}
    )
    async with client:
        candidates, errors = await resolve_system(client, system, timeout=5)
    assert errors == []
    candidate = candidates[0]
    assert candidate.version == "1.2.3"
    assert candidate.sha256 == HASH
    assert candidate.size == 4321
    assert candidate.released_at == "2026-01-02T03:04:05Z"
