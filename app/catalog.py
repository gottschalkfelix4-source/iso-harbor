"""Load and validate the system catalog.

A system definition is a small JSON document.  Keeping the catalog as
data (instead of code) makes it easy to add a distribution without
touching the application.  See ``catalog/README.md`` for the format.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

CATEGORY_LABELS: dict[str, str] = {
    "linux": "Linux",
    "windows": "Windows",
    "bsd": "BSD",
    "appliance": "Appliances",
    "tool": "Tools",
}

CATEGORY_ORDER = ["linux", "windows", "bsd", "appliance", "tool"]

RESOLVERS = {
    "flat_directory",
    "versioned_directory",
    "page_links",
    "archlinux",
    "fedora",
    "github_releases",
    "static",
}

ARCH_NAMES = {
    "x86_64": "x86-64",
    "aarch64": "ARM64",
    "riscv64": "RISC-V 64",
    "armhf": "ARM 32-bit",
    "i686": "x86 32-bit",
    "ppc64le": "PowerPC64 LE",
    "s390x": "s390x",
}

ARCH_ALIASES = {
    "amd64": "x86_64",
    "x86_64": "x86_64",
    "x64": "x86_64",
    "x86-64": "x86_64",
    "arm64": "aarch64",
    "aarch64": "aarch64",
    "riscv64": "riscv64",
    "armhf": "armhf",
    "armv7l": "armhf",
    "armv7": "armhf",
    "i386": "i686",
    "i486": "i686",
    "i586": "i686",
    "i686": "i686",
    "x86": "i686",
    "ppc64le": "ppc64le",
    "s390x": "s390x",
}


class CatalogError(ValueError):
    pass


def normalize_arch(value: str | None) -> str | None:
    if not value:
        return None
    return ARCH_ALIASES.get(value.strip().lower(), value.strip().lower())


@dataclass(frozen=True)
class Variant:
    id: str
    name: str
    main: bool = False
    description: str = ""


@dataclass(frozen=True)
class Arch:
    id: str
    name: str


@dataclass(frozen=True)
class FileRule:
    variant: str
    pattern: re.Pattern[str]
    arch: str | None = None
    version_group: str | None = None


@dataclass(frozen=True)
class Channel:
    id: str
    name: str
    resolver: str
    default: bool
    arch: str | None
    checksums: tuple[str, ...]
    checksum_from_links: bool
    checksum_suffixes: tuple[str, ...]
    raw: dict = field(repr=False)

    @property
    def is_rolling(self) -> bool:
        return self.id in {"rolling", "nightly", "weekly"}


@dataclass(frozen=True)
class System:
    id: str
    name: str
    category: str
    section: str
    description: str
    homepage: str
    color: str
    variants: tuple[Variant, ...]
    arches: tuple[Arch, ...]
    channels: tuple[Channel, ...]
    notes: str
    featured: bool
    raw: dict = field(repr=False)

    def variant(self, variant_id: str) -> Variant | None:
        for item in self.variants:
            if item.id == variant_id:
                return item
        return None

    @property
    def main_variant(self) -> Variant:
        for item in self.variants:
            if item.main:
                return item
        return self.variants[0]

    def channel(self, channel_id: str) -> Channel | None:
        for item in self.channels:
            if item.id == channel_id:
                return item
        return None

    @property
    def default_channels(self) -> tuple[Channel, ...]:
        selected = tuple(channel for channel in self.channels if channel.default)
        return selected or (self.channels[0],)

    @property
    def primary_channel(self) -> Channel:
        return self.default_channels[0]

    @property
    def monogram(self) -> str:
        words = [word for word in re.split(r"\s+", self.name) if word]
        if len(words) >= 2:
            return (words[0][0] + words[1][0]).upper()
        return self.name[:2].upper()

    def file_rules(self, channel: Channel) -> list[FileRule]:
        return parse_file_rules(channel.raw, self)


def parse_file_rules(channel_raw: dict, system: System) -> list[FileRule]:
    if channel_raw.get("resolver") == "static":
        return []
    rules: list[FileRule] = []
    for raw_rule in channel_raw.get("files", []):
        variant_id = raw_rule.get("variant")
        if variant_id not in {variant.id for variant in system.variants}:
            raise CatalogError(
                f"{system.id}/{channel_raw.get('id')}: unbekannte Variante {variant_id!r}"
            )
        try:
            pattern = re.compile(raw_rule["pattern"])
        except (KeyError, re.error) as exc:
            raise CatalogError(
                f"{system.id}/{channel_raw.get('id')}: ungültiges Dateimuster: {exc}"
            ) from exc
        rules.append(
            FileRule(
                variant=variant_id,
                pattern=pattern,
                arch=normalize_arch(raw_rule.get("arch")),
                version_group=raw_rule.get("version_group"),
            )
        )
    if not rules:
        raise CatalogError(f"{system.id}/{channel_raw.get('id')}: keine Dateimuster definiert")
    return rules


def _require(data: dict, key: str, where: str):
    if key not in data or data[key] in (None, "", []):
        raise CatalogError(f"{where}: Pflichtfeld {key!r} fehlt")
    return data[key]


def _load_system(path: Path) -> System:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise CatalogError(f"{path.name}: {exc}") from exc

    where = path.name
    system_id = _require(raw, "id", where)
    name = _require(raw, "name", where)
    category = _require(raw, "category", where)
    if category not in CATEGORY_LABELS:
        raise CatalogError(f"{where}: unbekannte Kategorie {category!r}")
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", system_id):
        raise CatalogError(f"{where}: ungültige ID {system_id!r}")
    homepage = _require(raw, "homepage", where)
    if not homepage.startswith(("http://", "https://")):
        raise CatalogError(f"{where}: homepage muss eine URL sein")

    raw_variants = _require(raw, "variants", where)
    variants: list[Variant] = []
    seen_variants: set[str] = set()
    for item in raw_variants:
        variant_id = _require(item, "id", where)
        if variant_id in seen_variants:
            raise CatalogError(f"{where}: doppelte Variante {variant_id!r}")
        seen_variants.add(variant_id)
        variants.append(
            Variant(
                id=variant_id,
                name=item.get("name", variant_id),
                main=bool(item.get("main", False)),
                description=item.get("description", ""),
            )
        )
    if sum(1 for item in variants if item.main) > 1:
        raise CatalogError(f"{where}: nur eine Hauptvariante erlaubt")

    raw_arches = raw.get("arches") or [{"id": "x86_64", "name": "x86-64"}]
    arches: list[Arch] = []
    seen_arches: set[str] = set()
    for item in raw_arches:
        arch_id = normalize_arch(item.get("id", ""))
        if not arch_id or arch_id in seen_arches:
            raise CatalogError(f"{where}: ungültige oder doppelte Architektur")
        seen_arches.add(arch_id)
        arches.append(Arch(id=arch_id, name=item.get("name", ARCH_NAMES.get(arch_id, arch_id))))

    raw_channels = _require(raw, "channels", where)
    channels: list[Channel] = []
    seen_channels: set[str] = set()
    for item in raw_channels:
        channel_id = _require(item, "id", where)
        if channel_id in seen_channels:
            raise CatalogError(f"{where}: doppelter Kanal {channel_id!r}")
        seen_channels.add(channel_id)
        resolver = _require(item, "resolver", where)
        if resolver not in RESOLVERS:
            raise CatalogError(f"{where}/{channel_id}: unbekannter Resolver {resolver!r}")
        arch = normalize_arch(item.get("arch"))
        if arch and arch not in seen_arches:
            raise CatalogError(f"{where}/{channel_id}: Architektur {arch!r} fehlt in system.arches")
        checksums = item.get("checksums") or []
        if isinstance(checksums, str):
            checksums = [checksums]
        channels.append(
            Channel(
                id=channel_id,
                name=item.get("name", channel_id),
                resolver=resolver,
                default=bool(item.get("default", False)),
                arch=arch,
                checksums=tuple(checksums),
                checksum_from_links=bool(item.get("checksum_from_links", False)),
                checksum_suffixes=tuple(item.get("checksum_suffixes") or [".sha256"]),
                raw=item,
            )
        )

    if sum(1 for item in channels if item.default) > 1:
        raise CatalogError(f"{where}: nur ein Standardkanal erlaubt")

    # Every variant should be reachable through a file rule or a static release.
    covered: set[str] = set()
    for channel in channels:
        if channel.resolver == "static":
            raw_releases = channel.raw.get("releases")
            if not isinstance(raw_releases, list) or not raw_releases:
                raise CatalogError(
                    f"{where}/{channel.id}: static benötigt eine nicht-leere releases-Liste"
                )
            for item in raw_releases:
                variant_id = item.get("variant")
                if variant_id not in seen_variants:
                    raise CatalogError(
                        f"{where}/{channel.id}: unbekannte Variante {variant_id!r} in releases"
                    )
                if not item.get("version"):
                    raise CatalogError(f"{where}/{channel.id}: static release ohne version")
                if not item.get("url"):
                    raise CatalogError(f"{where}/{channel.id}: static release ohne url")
                covered.add(variant_id)
        else:
            covered.update(
                rule.variant
                for rule in parse_file_rules(channel.raw, _DummySystem(system_id, variants))
            )

    missing = seen_variants - covered
    if missing:
        raise CatalogError(f"{where}: Varianten ohne Dateimuster: {', '.join(sorted(missing))}")

    return System(
        id=system_id,
        name=name,
        category=category,
        section=raw.get("section", ""),
        description=raw.get("description", ""),
        homepage=homepage,
        color=raw.get("color", "#38bdf8"),
        variants=tuple(variants),
        arches=tuple(arches),
        channels=tuple(channels),
        notes=raw.get("notes", ""),
        featured=bool(raw.get("featured", False)),
        raw=raw,
    )


class _DummySystem:
    """Minimal adapter used while validating file rules."""

    def __init__(self, system_id: str, variants: list[Variant]):
        self.id = system_id
        self.variants = tuple(variants)


def load_catalog(directory: Path) -> dict[str, System]:
    if not directory.is_dir():
        raise CatalogError(f"Katalogverzeichnis nicht gefunden: {directory}")

    systems: dict[str, System] = {}
    for path in sorted(directory.glob("*.json")):
        system = _load_system(path)
        if path.stem != system.id:
            raise CatalogError(f"{path.name}: Dateiname muss {system.id}.json sein")
        if system.id in systems:
            raise CatalogError(f"Doppelte System-ID: {system.id}")
        systems[system.id] = system

    if not systems:
        raise CatalogError(f"Keine Systemdefinitionen in {directory}")
    return systems


def ordered_systems(catalog: dict[str, System]) -> list[System]:
    category_rank = {name: index for index, name in enumerate(CATEGORY_ORDER)}
    return sorted(
        catalog.values(),
        key=lambda item: (
            category_rank.get(item.category, 99),
            0 if item.featured else 1,
            item.name.lower(),
        ),
    )


def _main() -> int:
    import sys

    path = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("catalog/systems")
    catalog = load_catalog(path)
    for system in ordered_systems(catalog):
        rules = sum(len(system.file_rules(channel)) for channel in system.channels)
        print(
            f"{system.id:16} {system.name:24} {system.category:10} "
            f"{len(system.variants)} Editionen, {len(system.channels)} Kanäle, {rules} Dateimuster"
        )
    print(f"\nOK: {len(catalog)} Systeme in {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(_main())
