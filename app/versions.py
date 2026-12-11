"""Small, dependency-free version ordering for distro release names.

The portal has to compare names like ``24.04.5.1``, ``2026.12.01``,
``9.3-1``, ``4.3.2-rc1`` and ``7.19``.  SemVer rules do not fit all of
them, so we compare the leading numeric parts and treat well-known
pre-release markers separately.
"""

from __future__ import annotations

import re

_PRE_RE = re.compile(
    r"(?:^|[._\-+\s])(?P<kind>alpha|beta|preview|pre|rc|dev|snapshot|stable|final|release)(?P<num>\d*)",
    re.IGNORECASE,
)
_LEADING_NUMBERS_RE = re.compile(r"^\s*[vVrR]?(\d+(?:[._\-]\d+)*)")
_ANY_NUMBERS_RE = re.compile(r"\d+")

_PRE_RANK = {
    "dev": -50,
    "snapshot": -45,
    "alpha": -40,
    "preview": -35,
    "beta": -30,
    "pre": -25,
    "rc": -20,
    "stable": 0,
    "final": 0,
    "release": 0,
}


def normalize_version(version: str) -> str:
    value = (version or "").strip()
    value = re.sub(r"\s+", " ", value)
    return value


def version_key(version: str) -> tuple[tuple[int, ...], int, str]:
    """Return a sortable key.  Bigger means newer."""

    value = normalize_version(version)
    match = _LEADING_NUMBERS_RE.match(value)
    if match:
        numbers = tuple(int(part) for part in re.split(r"[._\-]", match.group(1)))
    else:
        numbers = tuple(int(part) for part in _ANY_NUMBERS_RE.findall(value)[:8])

    # Pad so "45" and "45.0" compare identically.
    numbers = numbers + (0,) * max(0, 8 - len(numbers))

    pre_rank = 0
    pre = _PRE_RE.search(value)
    if pre:
        pre_rank = _PRE_RANK.get(pre.group("kind").lower(), 0)
        if pre.group("num"):
            # A later RC is newer than an earlier RC, but both stay
            # below the final release.
            pre_rank += min(int(pre.group("num")), 19)

    return numbers[:8], pre_rank, value.lower()


def sort_versions(versions, *, reverse: bool = True):
    return sorted(
        versions, key=lambda item: version_key(getattr(item, "version", item)), reverse=reverse
    )


def is_newer(candidate: str, current: str | None) -> bool:
    if not current:
        return True
    return version_key(candidate) > version_key(current)
