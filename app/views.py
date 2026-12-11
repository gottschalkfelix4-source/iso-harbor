from __future__ import annotations

import json
from collections import defaultdict
from datetime import UTC, datetime
from typing import Any

from .catalog import CATEGORY_LABELS, CATEGORY_ORDER, System
from .store import Store
from .versions import version_key

STATUS_META = {
    "remote": ("Nicht gespiegelt", "muted"),
    "queued": ("In Warteschlange", "queued"),
    "downloading": ("Wird geladen", "active"),
    "verifying": ("Wird geprüft", "active"),
    "ready": ("Im Mirror", "ready"),
    "error": ("Fehler", "error"),
}

STATUS_LABELS = {key: value[0] for key, value in STATUS_META.items()}
STATUS_CLASSES = {key: value[1] for key, value in STATUS_META.items()}


def human_size(value: float | None) -> str:
    if value is None:
        return "–"
    size = float(value)
    if size < 1024:
        return f"{int(size)} B"
    for unit in ("KB", "MB", "GB", "TB"):
        size /= 1024
        if size < 1024 or unit == "TB":
            return f"{size:.1f} {unit}".replace(".0 ", " ")
    return f"{size:.1f} TB"


def format_dt(value: str | None, *, relative: bool = False) -> str:
    if not value:
        return "–"
    try:
        parsed = datetime.fromisoformat(value)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=UTC)
    except ValueError:
        return value
    if relative:
        seconds = (datetime.now(UTC) - parsed).total_seconds()
        if seconds < 60:
            return "gerade eben"
        if seconds < 3600:
            return f"vor {int(seconds // 60)} Min."
        if seconds < 86400:
            return f"vor {int(seconds // 3600)} Std."
        if seconds < 604800:
            return f"vor {int(seconds // 86400)} Tagen"
    return parsed.strftime("%d.%m.%Y, %H:%M UTC")


def short_hash(value: str | None, length: int = 12) -> str:
    if not value:
        return "–"
    return value[:length] + "…" if len(value) > length else value


def state_defaults(system: System) -> dict[str, Any]:
    return {
        "system_id": system.id,
        "followed": 0,
        "auto_download": 1,
        "keep_versions": 1,
        "variants": "[]",
        "arches": json.dumps([system.arches[0].id]),
        "channels": "[]",
        "last_sync_at": None,
        "last_sync_error": None,
    }


def choose_display(system: System, rows: list[dict[str, Any]]) -> dict[str, Any] | None:
    if not rows:
        return None
    default_channels = {channel.id for channel in system.default_channels}
    preferred = [row for row in rows if row["channel"] in default_channels] or rows
    main = [row for row in preferred if row["variant"] == system.main_variant.id] or preferred
    arch = [row for row in main if row["arch"] == system.arches[0].id] or main
    return max(
        arch,
        key=lambda row: version_key(row.get("sort_version") or row["version"]),
    )


def build_cards(
    store: Store,
    systems: list[System],
) -> list[dict[str, Any]]:
    states = store.list_states()
    latest = store.latest_releases()
    ready = store.ready_by_system()
    counts = store.release_counts_by_system()
    active = store.active_downloads()
    active_systems = {row["system_id"] for row in active}
    by_system: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in latest:
        by_system[row["system_id"]].append(row)

    cards: list[dict[str, Any]] = []
    for system in systems:
        state = states.get(system.id) or state_defaults(system)
        rows = by_system.get(system.id, [])
        display = choose_display(system, rows)
        ready_info = ready.get(system.id, {})
        cards.append(
            {
                "system": system,
                "state": state,
                "display": display,
                "followed": bool(state["followed"]),
                "ready_count": int(ready_info.get("count") or 0),
                "ready_bytes": int(ready_info.get("bytes") or 0),
                "release_count": counts.get(system.id, 0),
                "syncing": system.id in active_systems,
                "has_error": bool(state.get("last_sync_error")),
                "local_url": f"/files/{display['id']}"
                if display and display["status"] == "ready"
                else None,
            }
        )
    return cards


def system_groups(system: System, releases: list[dict[str, Any]]) -> list[dict[str, Any]]:
    channel_order = {channel.id: index for index, channel in enumerate(system.channels)}
    variant_order = {variant.id: index for index, variant in enumerate(system.variants)}
    arch_order = {arch.id: index for index, arch in enumerate(system.arches)}
    grouped: dict[tuple[str, str, str], list[dict[str, Any]]] = defaultdict(list)
    for row in releases:
        grouped[(row["channel"], row["variant"], row["arch"])].append(row)

    groups: list[dict[str, Any]] = []
    for (channel_id, variant_id, arch_id), rows in sorted(
        grouped.items(),
        key=lambda item: (
            channel_order.get(item[0][0], 99),
            variant_order.get(item[0][1], 99),
            arch_order.get(item[0][2], 99),
        ),
    ):
        rows.sort(
            key=lambda row: version_key(row.get("sort_version") or row["version"]),
            reverse=True,
        )
        channels = {channel.id: channel for channel in system.channels}
        archived = [row for row in rows[1:] if row["status"] == "ready"]
        groups.append(
            {
                "channel": channel_id,
                "channel_name": channels[channel_id].name if channel_id in channels else channel_id,
                "variant": variant_id,
                "variant_name": system.variant(variant_id).name
                if system.variant(variant_id)
                else variant_id,
                "arch": arch_id,
                "latest": rows[0],
                "older": rows[1:],
                "count": len(rows),
                "ready_count": sum(1 for row in rows if row["status"] == "ready"),
                "archived_count": len(archived),
            }
        )
    return groups


def admin_rows(
    store: Store,
    systems: list[System],
) -> list[dict[str, Any]]:
    states = store.list_states()
    ready = store.ready_by_system()
    counts = store.release_counts_by_system()
    rows = []
    for system in systems:
        state = states.get(system.id) or state_defaults(system)
        ready_info = ready.get(system.id, {})
        rows.append(
            {
                "system": system,
                "state": state,
                "ready_count": int(ready_info.get("count") or 0),
                "ready_bytes": int(ready_info.get("bytes") or 0),
                "release_count": counts.get(system.id, 0),
            }
        )
    return rows


def summary(store: Store) -> dict[str, Any]:
    stats = store.stats()
    meta = store.all_meta()
    raw = meta.get("last_sync_summary")
    last_sync = None
    if raw:
        try:
            last_sync = json.loads(raw)
        except ValueError:
            last_sync = None
    return {
        "stats": stats,
        "meta": meta,
        "last_sync": last_sync,
        "last_sync_at": meta.get("last_sync_at"),
        "sync_status": meta.get("sync_status", "idle"),
    }


def category_counts(systems: list[System]) -> list[tuple[str, str, int]]:
    counts: dict[str, int] = defaultdict(int)
    for system in systems:
        counts[system.category] += 1
    return [
        (category, CATEGORY_LABELS[category], counts[category])
        for category in CATEGORY_ORDER
        if counts[category]
    ]


def enrich_release(row: dict[str, Any], systems: dict[str, System]) -> dict[str, Any]:
    system = systems.get(row.get("system_id", ""))
    enriched = dict(row)
    if system:
        variant = system.variant(row.get("variant", ""))
        enriched.update(
            {
                "system_name": system.name,
                "system_color": system.color,
                "system_monogram": system.monogram,
                "variant_name": variant.name if variant else row.get("variant"),
                "category": system.category,
            }
        )
    else:
        enriched.update(
            {
                "system_name": row.get("system_id", "Unbekannt"),
                "system_color": "#64748b",
                "system_monogram": "??",
                "variant_name": row.get("variant"),
                "category": "",
            }
        )
    return enriched


def enrich_all(rows: list[dict[str, Any]], systems: dict[str, System]) -> list[dict[str, Any]]:
    return [enrich_release(row, systems) for row in rows]
