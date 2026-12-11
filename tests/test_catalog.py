import json
from pathlib import Path

import pytest

from app.catalog import CatalogError, load_catalog, ordered_systems

CATALOG = Path(__file__).resolve().parent.parent / "catalog" / "systems"


def test_shipped_catalog_is_valid():
    catalog = load_catalog(CATALOG)
    assert len(catalog) == 23
    assert {"ubuntu", "debian", "fedora", "freebsd", "openbsd", "proxmox"} <= set(catalog)
    for system in ordered_systems(catalog):
        assert system.variants
        assert system.arches
        assert system.channels
        for channel in system.channels:
            if channel.resolver == "static":
                releases = channel.raw.get("releases", [])
                assert releases
                for release in releases:
                    assert system.variant(release["variant"]) is not None
            else:
                rules = system.file_rules(channel)
                assert rules
                for rule in rules:
                    assert system.variant(rule.variant) is not None


def test_categories_are_ordered():
    systems = ordered_systems(load_catalog(CATALOG))
    categories = [system.category for system in systems]
    assert categories == sorted(
        categories, key=lambda item: ["linux", "windows", "bsd", "appliance", "tool"].index(item)
    )


def test_unknown_variant_is_rejected(tmp_path: Path):
    raw = {
        "id": "broken",
        "name": "Broken",
        "category": "linux",
        "homepage": "https://example.com",
        "variants": [{"id": "main", "name": "Main", "main": True}],
        "channels": [
            {
                "id": "stable",
                "resolver": "flat_directory",
                "url": "https://example.com/",
                "arch": "x86_64",
                "files": [{"variant": "missing", "pattern": "^.*\\.iso$"}],
                "checksums": [],
            }
        ],
    }
    (tmp_path / "broken.json").write_text(json.dumps(raw))
    with pytest.raises(CatalogError, match="unbekannte Variante"):
        load_catalog(tmp_path)


def test_duplicate_channel_is_rejected(tmp_path: Path):
    raw = {
        "id": "broken",
        "name": "Broken",
        "category": "linux",
        "homepage": "https://example.com",
        "variants": [{"id": "main", "name": "Main", "main": True}],
        "channels": [
            {
                "id": "stable",
                "resolver": "flat_directory",
                "url": "https://example.com/",
                "arch": "x86_64",
                "files": [{"variant": "main", "pattern": "^.*\\.iso$"}],
                "checksums": [],
            },
            {
                "id": "stable",
                "resolver": "flat_directory",
                "url": "https://example.com/",
                "arch": "x86_64",
                "files": [{"variant": "main", "pattern": "^.*\\.iso$"}],
                "checksums": [],
            },
        ],
    }
    (tmp_path / "broken.json").write_text(json.dumps(raw))
    with pytest.raises(CatalogError, match="doppelter Kanal"):
        load_catalog(tmp_path)
