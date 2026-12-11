"""Release discovery.

Every channel has one resolver.  The resolver only *discovers* files and
their checksum locations; downloading and verifying happens later in
``downloads.py``.  This separation makes a sync cheap and lets the
portal show versions it has not mirrored yet.
"""

from __future__ import annotations

import logging
import os
import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import unquote, urljoin, urlsplit

import httpx

from .catalog import Channel, FileRule, System, normalize_arch
from .versions import normalize_version, version_key

log = logging.getLogger("isoharbor.resolvers")


class ResolverError(RuntimeError):
    pass


@dataclass
class Candidate:
    system_id: str
    channel: str
    version: str
    variant: str
    arch: str
    filename: str
    url: str
    checksum_urls: list[str] = field(default_factory=list)
    sha256: str | None = None
    size: int | None = None
    released_at: str | None = None
    checksum_url: str | None = None
    sort_version: str | None = None
    downloadable: bool = True
    checksum_optional: bool = False


@dataclass(frozen=True)
class Link:
    name: str
    is_dir: bool
    url: str

    @property
    def match_name(self) -> str:
        return self.name + "/" if self.is_dir else self.name


_LINK_RE = re.compile(r"""href\s*=\s*["']([^"']+)["']""", re.IGNORECASE)


def extract_links(document: str, base_url: str) -> list[Link]:
    links: list[Link] = []
    seen: set[str] = set()
    for raw in _LINK_RE.findall(document):
        href = raw.strip()
        if not href or href.startswith(("#", "?", "javascript:", "mailto:", "data:")):
            continue
        absolute = urljoin(base_url, href)
        parts = urlsplit(absolute)
        if parts.scheme not in {"http", "https"}:
            continue
        is_dir = parts.path.endswith("/")
        name = unquote(parts.path.rstrip("/").rsplit("/", 1)[-1])
        if name in {"", ".", ".."}:
            continue
        if absolute in seen:
            continue
        seen.add(absolute)
        links.append(Link(name=name, is_dir=is_dir, url=absolute))
    return links


async def _fetch_text(client: httpx.AsyncClient, url: str, timeout: float) -> str:
    response = await client.get(url, timeout=timeout)
    response.raise_for_status()
    return response.text


async def _fetch_json(client: httpx.AsyncClient, url: str, timeout: float) -> Any:
    response = await client.get(url, timeout=timeout)
    response.raise_for_status()
    return response.json()


def _format_context(
    *,
    filename: str,
    version: str,
    version_dir: str,
    arch: str,
    arch_token: str,
) -> dict[str, str]:
    return {
        "filename": filename,
        "base": os.path.splitext(filename)[0],
        "version": version,
        "version_dir": version_dir,
        "arch": arch,
        "arch_token": arch_token,
    }


def _checksum_urls(channel: Channel, folder_url: str, context: dict[str, str]) -> list[str]:
    urls: list[str] = []
    for template in channel.checksums:
        try:
            value = template.format(**context)
        except KeyError as exc:
            raise ResolverError(f"Unbekannter Platzhalter in Checksummen-Vorlage: {exc}") from exc
        urls.append(urljoin(folder_url, value))
    return urls


def _version_from_match(
    match: re.Match[str],
    rule: FileRule,
    channel: Channel,
    directory_version: str | None,
) -> str | None:
    if rule.version_group and rule.version_group in match.groupdict():
        return match.group(rule.version_group)
    if "version" in match.groupdict():
        return match.group("version")
    if channel.raw.get("version_from") == "file":
        return None
    return directory_version


async def _resolve_static(
    client: httpx.AsyncClient,
    system: System,
    channel: Channel,
    timeout: float,
) -> list[Candidate]:
    candidates: list[Candidate] = []
    for item in channel.raw.get("releases", []):
        variant_id = str(item["variant"])
        arch = normalize_arch(item.get("arch") or channel.arch)
        if not arch or arch not in {entry.id for entry in system.arches}:
            log.debug("%s: static release mit unbekannter Architektur übersprungen", system.id)
            continue
        url = str(item["url"])
        filename = str(item.get("filename") or url.rstrip("/").rsplit("/", 1)[-1])
        candidates.append(
            Candidate(
                system_id=system.id,
                channel=channel.id,
                version=normalize_version(str(item["version"])),
                variant=variant_id,
                arch=arch,
                filename=filename,
                url=url,
                sha256=(item.get("sha256") or "").lower() or None,
                size=int(item["size"]) if item.get("size") else None,
                released_at=item.get("released_at"),
                sort_version=item.get("sort_version"),
                downloadable=bool(item.get("downloadable", True)),
                checksum_optional=bool(item.get("checksum_optional", False)),
            )
        )
    return candidates


async def _resolve_flat(
    client: httpx.AsyncClient,
    system: System,
    channel: Channel,
    timeout: float,
) -> list[Candidate]:
    url = channel.raw["url"]
    if not url.endswith("/"):
        url += "/"
    document = await _fetch_text(client, url, timeout)
    links = extract_links(document, url)
    rules = system.file_rules(channel)
    candidates: list[Candidate] = []
    for rule in rules:
        for link in links:
            if link.is_dir:
                continue
            match = rule.pattern.fullmatch(link.name)
            if not match:
                continue
            version = _version_from_match(match, rule, channel, None)
            if not version:
                raise ResolverError(
                    f"{system.id}/{channel.id}: keine Version in {link.name!r} gefunden"
                )
            arch_token = match.groupdict().get("arch") or (rule.arch or channel.arch or "")
            arch = normalize_arch(arch_token)
            if not arch:
                raise ResolverError(
                    f"{system.id}/{channel.id}: Architektur fehlt für {link.name!r}"
                )
            if arch not in {item.id for item in system.arches}:
                log.debug("%s: Architektur %s wird nicht angeboten, übersprungen", system.id, arch)
                continue
            candidate = Candidate(
                system_id=system.id,
                channel=channel.id,
                version=normalize_version(version),
                variant=rule.variant,
                arch=arch,
                filename=link.name,
                url=link.url,
                checksum_urls=_checksum_urls(
                    channel,
                    url,
                    _format_context(
                        filename=link.name,
                        version=version,
                        version_dir=version,
                        arch=arch,
                        arch_token=arch_token,
                    ),
                ),
            )
            candidates.append(candidate)
    return candidates


async def _resolve_versioned(
    client: httpx.AsyncClient,
    system: System,
    channel: Channel,
    timeout: float,
) -> list[Candidate]:
    index_url = channel.raw["index_url"]
    if not index_url.endswith("/"):
        index_url += "/"
    version_pattern = re.compile(channel.raw["version_pattern"])
    index_document = await _fetch_text(client, index_url, timeout)
    version_links = [
        link
        for link in extract_links(index_document, index_url)
        if link.is_dir and version_pattern.fullmatch(link.match_name)
    ]
    if not version_links:
        raise ResolverError(f"{system.id}/{channel.id}: keine Versionsverzeichnisse gefunden")

    rules = system.file_rules(channel)
    candidates: list[Candidate] = []
    max_versions = int(channel.raw.get("max_versions", 0) or 0)
    if max_versions:

        def sort_value(link: Link) -> tuple:
            match = version_pattern.fullmatch(link.match_name)
            return version_key((match.groupdict().get("version") if match else None) or link.name)

        version_links.sort(key=sort_value, reverse=True)
        version_links = version_links[:max_versions]

    for version_link in version_links:
        version_match = version_pattern.fullmatch(version_link.match_name)
        if not version_match:
            continue
        directory_version = version_match.groupdict().get("version") or version_link.name
        folder_template = channel.raw["folder"]
        folder = folder_template.format(
            version=directory_version,
            version_dir=version_link.name,
            arch=channel.arch or "",
            arch_token=channel.raw.get("arch_token", channel.arch or ""),
        )
        folder_url = urljoin(index_url, folder)
        if not folder_url.endswith("/"):
            folder_url += "/"
        try:
            folder_document = await _fetch_text(client, folder_url, timeout)
        except httpx.HTTPError as exc:
            log.warning("%s: %s nicht erreichbar: %s", system.id, folder_url, exc)
            continue
        folder_links = extract_links(folder_document, folder_url)
        for rule in rules:
            for link in folder_links:
                if link.is_dir:
                    continue
                match = rule.pattern.fullmatch(link.name)
                if not match:
                    continue
                version = _version_from_match(match, rule, channel, directory_version)
                if not version:
                    raise ResolverError(
                        f"{system.id}/{channel.id}: Muster für {link.name!r} enthält keine Version"
                    )
                arch_token = match.groupdict().get("arch") or (rule.arch or channel.arch or "")
                arch = normalize_arch(arch_token)
                if not arch or arch not in {item.id for item in system.arches}:
                    continue
                candidate = Candidate(
                    system_id=system.id,
                    channel=channel.id,
                    version=normalize_version(version),
                    variant=rule.variant,
                    arch=arch,
                    filename=link.name,
                    url=link.url,
                    checksum_urls=_checksum_urls(
                        channel,
                        folder_url,
                        _format_context(
                            filename=link.name,
                            version=version,
                            version_dir=directory_version,
                            arch=arch,
                            arch_token=arch_token,
                        ),
                    ),
                )
                candidates.append(candidate)
    return candidates


async def _resolve_page(
    client: httpx.AsyncClient,
    system: System,
    channel: Channel,
    timeout: float,
) -> list[Candidate]:
    page_url = channel.raw["url"]
    document = await _fetch_text(client, page_url, timeout)
    links = extract_links(document, page_url)
    allowed = channel.raw.get("allowed_domains") or []
    preferred = channel.raw.get("preferred_domains") or []

    def host_allowed(url: str) -> bool:
        host = (urlsplit(url).hostname or "").lower()
        if not allowed:
            return True
        return any(host == item.lower() or host.endswith("." + item.lower()) for item in allowed)

    file_links = [link for link in links if not link.is_dir and host_allowed(link.url)]
    rules = system.file_rules(channel)
    candidates: list[Candidate] = []
    for rule in rules:
        matches: list[tuple[Link, re.Match[str]]] = []
        for link in file_links:
            match = rule.pattern.fullmatch(link.name)
            if match:
                matches.append((link, match))
        # Prefer the project's own CDN if a page offers several mirrors.
        if preferred:
            matches.sort(
                key=lambda item: (
                    0
                    if any(
                        (urlsplit(item[0].url).hostname or "").endswith(domain)
                        for domain in preferred
                    )
                    else 1
                )
            )
        for link, match in matches:
            version = _version_from_match(match, rule, channel, None)
            if not version:
                raise ResolverError(f"{system.id}/{channel.id}: keine Version in {link.name!r}")
            arch_token = match.groupdict().get("arch") or (rule.arch or channel.arch or "")
            arch = normalize_arch(arch_token)
            if not arch or arch not in {item.id for item in system.arches}:
                continue
            checksum_extras: list[str] = []
            if channel.checksum_from_links:
                for suffix in channel.checksum_suffixes:
                    target = link.name + suffix
                    for possible in links:
                        if possible.name == target:
                            checksum_extras.append(possible.url)
                            break
            candidates.append(
                Candidate(
                    system_id=system.id,
                    channel=channel.id,
                    version=normalize_version(version),
                    variant=rule.variant,
                    arch=arch,
                    filename=link.name,
                    url=link.url,
                    checksum_urls=checksum_extras,
                )
            )
    return candidates


async def _resolve_archlinux(
    client: httpx.AsyncClient,
    system: System,
    channel: Channel,
    timeout: float,
) -> list[Candidate]:
    feed = await _fetch_json(client, channel.raw["feed"], timeout)
    mirror = channel.raw["mirror"].rstrip("/")
    variant = channel.raw.get("variant", system.main_variant.id)
    arch = channel.arch or "x86_64"
    candidates: list[Candidate] = []
    for release in feed.get("releases", []):
        if release.get("available") is False:
            continue
        iso_url = str(release.get("iso_url") or "")
        if not iso_url:
            continue
        filename = iso_url.rstrip("/").rsplit("/", 1)[-1]
        if not filename.endswith(".iso"):
            continue
        torrent = release.get("torrent") or {}
        candidates.append(
            Candidate(
                system_id=system.id,
                channel=channel.id,
                version=normalize_version(str(release.get("version") or "")),
                variant=variant,
                arch=arch,
                filename=filename,
                url=mirror + iso_url,
                sha256=(release.get("sha256_sum") or "").lower() or None,
                size=int(torrent.get("file_length") or 0) or None,
                released_at=release.get("release_date"),
                checksum_url=channel.raw["feed"],
            )
        )
    return candidates


def _fedora_version(label: str, testing: bool) -> str:
    if testing:
        return label.strip()
    match = re.match(r"^(\d+)", label.strip())
    return match.group(1) if match else label.strip()


async def _resolve_fedora(
    client: httpx.AsyncClient,
    system: System,
    channel: Channel,
    timeout: float,
) -> list[Candidate]:
    feed = await _fetch_json(client, channel.raw["url"], timeout)
    if not isinstance(feed, list):
        raise ResolverError("Fedora-Feed hat ein unerwartetes Format")
    testing = channel.raw.get("mode", "stable") == "testing"
    feed_arch = channel.raw.get("feed_arch", "x86_64")
    arch = channel.arch or "x86_64"
    rules = system.file_rules(channel)
    candidates: list[Candidate] = []

    stable_majors: set[int] = set()
    for entry in feed:
        link = str(entry.get("link") or "")
        label = str(entry.get("version") or "")
        if (
            "/releases/test/" not in link
            and not re.search(r"(alpha|beta|rc)", label, re.IGNORECASE)
            and (match := re.match(r"^(\d+)", label))
        ):
            stable_majors.add(int(match.group(1)))
    newest_stable = max(stable_majors) if stable_majors else 0

    for entry in feed:
        link = str(entry.get("link") or "")
        if not link.endswith(".iso") or entry.get("arch") != feed_arch:
            continue
        is_test_path = "/releases/test/" in link
        version_label = str(entry.get("version") or "")
        if testing:
            if not is_test_path or not re.search(r"(alpha|beta|rc)", version_label, re.IGNORECASE):
                continue
            # Fedora keeps stale test/ records around after the final
            # release.  Only show betas that are newer than the newest
            # stable major.
            major_match = re.match(r"^(\d+)", version_label)
            if major_match and int(major_match.group(1)) <= newest_stable:
                continue
        elif is_test_path or re.search(r"(alpha|beta|rc)", version_label, re.IGNORECASE):
            continue
        filename = link.rstrip("/").rsplit("/", 1)[-1]
        for rule in rules:
            if not rule.pattern.fullmatch(filename):
                continue
            size = entry.get("size")
            candidates.append(
                Candidate(
                    system_id=system.id,
                    channel=channel.id,
                    version=_fedora_version(version_label, testing),
                    variant=rule.variant,
                    arch=arch,
                    filename=filename,
                    url=link,
                    sha256=(entry.get("sha256") or "").lower() or None,
                    size=int(size) if size else None,
                    checksum_url=channel.raw["url"],
                )
            )
            break
    return candidates


async def _resolve_github(
    client: httpx.AsyncClient,
    system: System,
    channel: Channel,
    timeout: float,
    github_token: str | None,
) -> list[Candidate]:
    repo = channel.raw["repo"]
    url = f"https://api.github.com/repos/{repo}/releases?per_page=15"
    headers = {"Accept": "application/vnd.github+json"}
    if github_token:
        headers["Authorization"] = f"Bearer {github_token}"
    response = await client.get(url, timeout=timeout, headers=headers)
    if response.status_code == 403:
        raise ResolverError("GitHub-API-Limit erreicht. Bitte GITHUB_TOKEN setzen (siehe README).")
    response.raise_for_status()
    releases = response.json()
    if not isinstance(releases, list):
        raise ResolverError("GitHub-API hat ein unerwartetes Format geliefert")

    rules = system.file_rules(channel)
    skip_prerelease = bool(channel.raw.get("skip_prereleases", True))
    candidates: list[Candidate] = []
    for release in releases:
        if release.get("draft"):
            continue
        if skip_prerelease and release.get("prerelease"):
            continue
        version = str(release.get("tag_name") or "").strip()
        if version.lower().startswith("v"):
            version = version[1:]
        published = release.get("published_at")
        for asset in release.get("assets") or []:
            filename = str(asset.get("name") or "")
            for rule in rules:
                if not rule.pattern.fullmatch(filename):
                    continue
                digest = str(asset.get("digest") or "")
                sha256 = digest[7:].lower() if digest.lower().startswith("sha256:") else None
                candidates.append(
                    Candidate(
                        system_id=system.id,
                        channel=channel.id,
                        version=normalize_version(version),
                        variant=rule.variant,
                        arch=rule.arch or channel.arch or "x86_64",
                        filename=filename,
                        url=str(asset.get("browser_download_url") or ""),
                        sha256=sha256,
                        size=int(asset.get("size") or 0) or None,
                        released_at=published,
                        checksum_url=f"https://api.github.com/repos/{repo}/releases",
                    )
                )
                break
    return candidates


def _dedupe(candidates: Iterable[Candidate]) -> list[Candidate]:
    result: list[Candidate] = []
    seen: set[tuple[str, str, str, str, str]] = set()
    for candidate in candidates:
        key = (
            candidate.system_id,
            candidate.channel,
            candidate.variant,
            candidate.arch,
            candidate.filename,
        )
        if key in seen:
            continue
        seen.add(key)
        result.append(candidate)
    return result


async def resolve_system(
    client: httpx.AsyncClient,
    system: System,
    *,
    timeout: float,
    github_token: str | None = None,
) -> tuple[list[Candidate], list[str]]:
    candidates: list[Candidate] = []
    errors: list[str] = []
    for channel in system.channels:
        try:
            if channel.resolver == "flat_directory":
                found = await _resolve_flat(client, system, channel, timeout)
            elif channel.resolver == "versioned_directory":
                found = await _resolve_versioned(client, system, channel, timeout)
            elif channel.resolver == "page_links":
                found = await _resolve_page(client, system, channel, timeout)
            elif channel.resolver == "archlinux":
                found = await _resolve_archlinux(client, system, channel, timeout)
            elif channel.resolver == "fedora":
                found = await _resolve_fedora(client, system, channel, timeout)
            elif channel.resolver == "github_releases":
                found = await _resolve_github(client, system, channel, timeout, github_token)
            elif channel.resolver == "static":
                found = await _resolve_static(client, system, channel, timeout)
            else:  # pragma: no cover - catalog validation prevents this
                raise ResolverError(f"Unbekannter Resolver {channel.resolver!r}")
            candidates.extend(found)
        except Exception as exc:  # noqa: BLE001 - one bad channel must not kill the sync
            message = f"{system.name} / {channel.name}: {exc}"
            log.warning("Sync-Fehler: %s", message)
            errors.append(message)
    return _dedupe(candidates), errors
