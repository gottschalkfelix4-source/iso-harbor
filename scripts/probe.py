#!/usr/bin/env python3
"""Probe the configured sources without writing to the database.

Usage:
    python scripts/probe.py debian fedora
    python scripts/probe.py --all

Useful when adding a new system to the catalog.
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import sys
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.catalog import load_catalog
from app.resolvers import resolve_system
from app.versions import version_key
from app.views import human_size


async def main() -> int:
    parser = argparse.ArgumentParser(description="ISO Harbor Quellen-Probe")
    parser.add_argument("systems", nargs="*", help="System-IDs (z. B. debian fedora)")
    parser.add_argument("--all", action="store_true", help="alle Systeme prüfen")
    parser.add_argument("--timeout", type=float, default=45.0)
    parser.add_argument("--verbose", action="store_true")
    args = parser.parse_args()

    if not args.systems and not args.all:
        parser.error("Bitte System-IDs angeben oder --all verwenden.")

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.WARNING,
        format="%(levelname)s %(name)s: %(message)s",
    )
    catalog = load_catalog(ROOT / "catalog" / "systems")
    selected = list(catalog.values()) if args.all else []
    for system_id in args.systems:
        if system_id not in catalog:
            print(f"Unbekanntes System: {system_id}", file=sys.stderr)
            return 2
        selected.append(catalog[system_id])

    failed = 0
    async with httpx.AsyncClient(
        headers={"User-Agent": "ISO-Harbor-probe/0.1"},
        follow_redirects=True,
        timeout=args.timeout,
    ) as client:
        for system in selected:
            candidates, errors = await resolve_system(client, system, timeout=args.timeout)
            candidates.sort(key=lambda item: version_key(item.version), reverse=True)
            print(f"\n== {system.name} ({system.id}) · {len(candidates)} Dateien")
            for candidate in candidates[:12]:
                print(
                    f"  {candidate.version:<14} {candidate.variant:<14} "
                    f"{candidate.arch:<8} {candidate.filename}"
                )
                if candidate.sha256:
                    print(f"      sha256 {candidate.sha256[:24]}…  {human_size(candidate.size)}")
                elif candidate.checksum_urls:
                    print(f"      Prüfsumme: {candidate.checksum_urls[0]}")
                else:
                    print("      !! keine Prüfsumme veröffentlicht")
            if len(candidates) > 12:
                print(f"  … und {len(candidates) - 12} weitere")
            for error in errors:
                failed += 1
                print(f"  FEHLER: {error}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
