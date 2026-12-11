"""Checksum parsing and hashing helpers.

Upstream projects publish checksums in a surprising number of formats:
GNU coreutils (``hash  file``), BSD (``SHA256 (file) = hash``), a bare
hash on one line, or a PGP-clearsigned file that contains any of those.
All of them are handled here.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Callable
from pathlib import Path

_HEX64 = re.compile(r"^[0-9a-fA-F]{64}$")
_HEX128 = re.compile(r"^[0-9a-fA-F]{128}$")
_BSD = re.compile(
    r"^(?:SHA256|SHA-256)\s*\((?P<name>[^)]+)\)\s*=\s*(?P<hash>[0-9a-fA-F]{64})\s*$",
    re.IGNORECASE,
)
_GNU = re.compile(r"^(?P<hash>[0-9a-fA-F]{64})\s+[* ]?(?P<name>.+?)\s*$")
_SINGLE = re.compile(r"^(?P<hash>[0-9a-fA-F]{64})$")
_ANY_HEX64 = re.compile(r"(?<![0-9a-fA-F])(?P<hash>[0-9a-fA-F]{64})(?![0-9a-fA-F])")


def _basename(name: str) -> str:
    value = name.strip().lstrip("*").strip()
    value = value.replace("\\", "/").rsplit("/", 1)[-1]
    return value.lstrip("./") if value.startswith("./") else value


def parse_checksum(text: str, filename: str) -> str | None:
    """Find the SHA-256 for *filename* in a checksum document."""

    target = _basename(filename)
    candidates: list[str] = []

    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith(("#", "-")):
            continue

        bsd = _BSD.match(line)
        if bsd:
            if _basename(bsd.group("name")) == target:
                return bsd.group("hash").lower()
            continue

        gnu = _GNU.match(line)
        if gnu:
            if _basename(gnu.group("name")) == target:
                return gnu.group("hash").lower()
            continue

        single = _SINGLE.match(line)
        if single:
            candidates.append(single.group("hash").lower())

    # Some projects publish a file that only contains the hash.
    if len(candidates) == 1:
        return candidates[0]

    # Last resort: a single SHA-256 anywhere in the document.  Only use
    # this when no filename/format matched, to avoid guessing when the
    # document contains several hashes.
    all_hashes = _ANY_HEX64.findall(text)
    if len(all_hashes) == 1:
        return all_hashes[0].lower()

    return None


def parse_any_sha256(text: str) -> str | None:
    """Return the first SHA-256 in *text*, ignoring SHA-512 lines."""

    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        for match in _ANY_HEX64.finditer(line):
            value = match.group("hash")
            # A 64-char match inside a 128-char SHA-512 is surrounded by
            # hex characters and is excluded by the look-around above.
            if _HEX128.fullmatch(line):
                continue
            return value.lower()
    match = re.search(r"\b[0-9a-fA-F]{64}\b", text)
    return match.group(0).lower() if match else None


def sha256_file(
    path: Path,
    *,
    chunk_size: int = 4 * 1024 * 1024,
    progress: Callable[[int, int], None] | None = None,
) -> str:
    digest = hashlib.sha256()
    total = path.stat().st_size
    done = 0
    with path.open("rb") as handle:
        while True:
            chunk = handle.read(chunk_size)
            if not chunk:
                break
            digest.update(chunk)
            done += len(chunk)
            if progress:
                progress(done, total)
    return digest.hexdigest()
