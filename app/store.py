from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .versions import version_key


def utcnow() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat()


SCHEMA = """
CREATE TABLE IF NOT EXISTS system_state (
    system_id       TEXT PRIMARY KEY,
    followed        INTEGER NOT NULL DEFAULT 0,
    auto_download   INTEGER NOT NULL DEFAULT 1,
    keep_versions   INTEGER NOT NULL DEFAULT 1,
    variants        TEXT NOT NULL DEFAULT '[]',
    arches          TEXT NOT NULL DEFAULT '["x86_64"]',
    channels        TEXT NOT NULL DEFAULT '[]',
    last_sync_at    TEXT,
    last_sync_error TEXT,
    created_at      TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS releases (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    system_id       TEXT NOT NULL,
    channel         TEXT NOT NULL,
    version         TEXT NOT NULL,
    sort_version    TEXT,
    variant         TEXT NOT NULL,
    arch            TEXT NOT NULL,
    filename        TEXT NOT NULL,
    url             TEXT NOT NULL,
    size            INTEGER,
    sha256          TEXT,
    checksum_url    TEXT,
    released_at     TEXT,
    downloadable     INTEGER NOT NULL DEFAULT 1,
    checksum_optional INTEGER NOT NULL DEFAULT 0,
    status          TEXT NOT NULL DEFAULT 'remote',
    local_path      TEXT,
    verified        INTEGER NOT NULL DEFAULT 0,
    bytes_done      INTEGER NOT NULL DEFAULT 0,
    attempts        INTEGER NOT NULL DEFAULT 0,
    force_unverified INTEGER NOT NULL DEFAULT 0,
    error           TEXT,
    is_latest       INTEGER NOT NULL DEFAULT 0,
    downloaded_at   TEXT,
    first_seen      TEXT NOT NULL,
    updated_at      TEXT NOT NULL,
    UNIQUE(system_id, channel, variant, arch, filename)
);

CREATE INDEX IF NOT EXISTS idx_releases_system ON releases(system_id);
CREATE INDEX IF NOT EXISTS idx_releases_latest ON releases(system_id, is_latest);
CREATE INDEX IF NOT EXISTS idx_releases_status ON releases(status);

CREATE TABLE IF NOT EXISTS events (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    ts          TEXT NOT NULL,
    level       TEXT NOT NULL,
    system_id   TEXT,
    message     TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS meta (
    key     TEXT PRIMARY KEY,
    value   TEXT
);
"""

# SQLite does not allow a partial index on a missing column; the schema
# above is adjusted at runtime if an older database is opened.
_SCHEMA_FIXES = (
    ("releases", "downloaded_at", "ALTER TABLE releases ADD COLUMN downloaded_at TEXT"),
    (
        "releases",
        "force_unverified",
        "ALTER TABLE releases ADD COLUMN force_unverified INTEGER NOT NULL DEFAULT 0",
    ),
    ("releases", "sort_version", "ALTER TABLE releases ADD COLUMN sort_version TEXT"),
    (
        "releases",
        "downloadable",
        "ALTER TABLE releases ADD COLUMN downloadable INTEGER NOT NULL DEFAULT 1",
    ),
    (
        "releases",
        "checksum_optional",
        "ALTER TABLE releases ADD COLUMN checksum_optional INTEGER NOT NULL DEFAULT 0",
    ),
    (
        "system_state",
        "channels",
        "ALTER TABLE system_state ADD COLUMN channels TEXT NOT NULL DEFAULT '[]'",
    ),
)

_STATE_FIELDS = {
    "followed",
    "auto_download",
    "keep_versions",
    "variants",
    "arches",
    "channels",
    "last_sync_at",
    "last_sync_error",
}

_RELEASE_FIELDS = {
    "version",
    "sort_version",
    "url",
    "size",
    "sha256",
    "checksum_url",
    "released_at",
    "downloadable",
    "checksum_optional",
    "status",
    "local_path",
    "verified",
    "bytes_done",
    "attempts",
    "force_unverified",
    "error",
    "is_latest",
    "downloaded_at",
    "updated_at",
}


class Store:
    def __init__(self, path: Path):
        self.path = path

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        connection = sqlite3.connect(self.path, timeout=30)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA busy_timeout = 15000")
        try:
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def init(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as connection:
            connection.execute("PRAGMA journal_mode = WAL")
            connection.executescript(SCHEMA)
        # Bring older databases up to date before creating the partial
        # index (it depends on downloaded_at).
        with self.connect() as connection:
            columns = {
                row["name"] for row in connection.execute("PRAGMA table_info(releases)").fetchall()
            }
            state_columns = {
                row["name"]
                for row in connection.execute("PRAGMA table_info(system_state)").fetchall()
            }
            for table, column, statement in _SCHEMA_FIXES:
                existing = columns if table == "releases" else state_columns
                if column not in existing:
                    connection.execute(statement)
            connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_releases_ready "
                "ON releases(status, downloaded_at) WHERE status = 'ready'"
            )

    # -- system state -------------------------------------------------
    def seed_systems(self, defaults: dict[str, str]) -> None:
        now = utcnow()
        with self.connect() as connection:
            for system_id, arch in defaults.items():
                connection.execute(
                    "INSERT OR IGNORE INTO system_state "
                    "(system_id, arches, created_at) VALUES (?, ?, ?)",
                    (system_id, json.dumps([arch]), now),
                )

    def get_state(self, system_id: str) -> dict[str, Any] | None:
        with self.connect() as connection:
            row = connection.execute(
                "SELECT * FROM system_state WHERE system_id = ?", (system_id,)
            ).fetchone()
        return dict(row) if row else None

    def list_states(self) -> dict[str, dict[str, Any]]:
        with self.connect() as connection:
            rows = connection.execute("SELECT * FROM system_state").fetchall()
        return {row["system_id"]: dict(row) for row in rows}

    def update_state(self, system_id: str, **fields: Any) -> None:
        unknown = set(fields) - _STATE_FIELDS
        if unknown:
            raise ValueError(f"Unbekannte State-Felder: {unknown}")
        if not fields:
            return
        for key in ("variants", "arches", "channels"):
            if key in fields and not isinstance(fields[key], str):
                fields[key] = json.dumps(fields[key])
        assignments = ", ".join(f"{key} = ?" for key in fields)
        with self.connect() as connection:
            connection.execute(
                f"UPDATE system_state SET {assignments} WHERE system_id = ?",
                (*fields.values(), system_id),
            )

    # -- releases -----------------------------------------------------
    def get_release(self, release_id: int) -> dict[str, Any] | None:
        with self.connect() as connection:
            row = connection.execute(
                "SELECT * FROM releases WHERE id = ?", (release_id,)
            ).fetchone()
        return dict(row) if row else None

    def get_release_by_key(
        self, system_id: str, channel: str, variant: str, arch: str, filename: str
    ) -> dict[str, Any] | None:
        with self.connect() as connection:
            row = connection.execute(
                "SELECT * FROM releases WHERE system_id = ? AND channel = ? "
                "AND variant = ? AND arch = ? AND filename = ?",
                (system_id, channel, variant, arch, filename),
            ).fetchone()
        return dict(row) if row else None

    def existing_releases(self, system_id: str) -> dict[tuple[str, str, str, str], dict[str, Any]]:
        with self.connect() as connection:
            rows = connection.execute(
                "SELECT * FROM releases WHERE system_id = ?", (system_id,)
            ).fetchall()
        return {
            (row["channel"], row["variant"], row["arch"], row["filename"]): dict(row)
            for row in rows
        }

    def upsert_release(self, data: dict[str, Any]) -> tuple[int, bool, bool]:
        """Insert or update one release.

        Returns ``(id, created, hash_changed)``.
        """

        now = utcnow()
        key = (data["system_id"], data["channel"], data["variant"], data["arch"], data["filename"])
        existing = self.get_release_by_key(*key)
        if existing:
            values: dict[str, Any] = {
                "version": data["version"],
                "url": data["url"],
                "updated_at": now,
            }
            # Metadata feeds do not always publish a size or release
            # date.  Do not erase values learned during a download.
            if data.get("size") is not None:
                values["size"] = data["size"]
            if data.get("sha256"):
                values["sha256"] = data["sha256"]
            if data.get("checksum_url"):
                values["checksum_url"] = data["checksum_url"]
            if data.get("released_at"):
                values["released_at"] = data["released_at"]
            if data.get("sort_version") is not None:
                values["sort_version"] = data["sort_version"]
            if data.get("downloadable") is not None:
                values["downloadable"] = 1 if data["downloadable"] else 0
            if data.get("checksum_optional") is not None:
                values["checksum_optional"] = 1 if data["checksum_optional"] else 0
            changed = bool(
                existing.get("sha256")
                and data.get("sha256")
                and existing["sha256"].lower() != data["sha256"].lower()
            )
            if changed:
                values["status"] = "remote"
                values["verified"] = 0
                values["bytes_done"] = 0
                values["error"] = None
            self.update_release(existing["id"], **values)
            return existing["id"], False, changed

        with self.connect() as connection:
            cursor = connection.execute(
                "INSERT INTO releases "
                "(system_id, channel, version, sort_version, variant, arch, filename, "
                " url, size, sha256, checksum_url, released_at, downloadable, "
                " checksum_optional, status, first_seen, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'remote', ?, ?)",
                (
                    data["system_id"],
                    data["channel"],
                    data["version"],
                    data.get("sort_version"),
                    data["variant"],
                    data["arch"],
                    data["filename"],
                    data["url"],
                    data.get("size"),
                    data.get("sha256"),
                    data.get("checksum_url"),
                    data.get("released_at"),
                    1 if data.get("downloadable", True) else 0,
                    1 if data.get("checksum_optional", False) else 0,
                    now,
                    now,
                ),
            )
            return int(cursor.lastrowid), True, False

    def update_release(self, release_id: int, **fields: Any) -> None:
        unknown = set(fields) - _RELEASE_FIELDS
        if unknown:
            raise ValueError(f"Unbekannte Release-Felder: {unknown}")
        if not fields:
            return
        fields.setdefault("updated_at", utcnow())
        assignments = ", ".join(f"{key} = ?" for key in fields)
        with self.connect() as connection:
            connection.execute(
                f"UPDATE releases SET {assignments} WHERE id = ?",
                (*fields.values(), release_id),
            )

    def releases_for_system(self, system_id: str) -> list[dict[str, Any]]:
        with self.connect() as connection:
            rows = connection.execute(
                "SELECT * FROM releases WHERE system_id = ?", (system_id,)
            ).fetchall()
        return [dict(row) for row in rows]

    def latest_releases(self) -> list[dict[str, Any]]:
        with self.connect() as connection:
            rows = connection.execute(
                "SELECT * FROM releases WHERE is_latest = 1 ORDER BY system_id"
            ).fetchall()
        return [dict(row) for row in rows]

    def mark_latest(self, system_id: str) -> None:
        with self.connect() as connection:
            rows = [
                dict(row)
                for row in connection.execute(
                    "SELECT id, channel, variant, arch, version, sort_version, released_at "
                    "FROM releases WHERE system_id = ?",
                    (system_id,),
                ).fetchall()
            ]
            groups: dict[tuple[str, str, str], list[dict[str, Any]]] = {}
            for row in rows:
                groups.setdefault((row["channel"], row["variant"], row["arch"]), []).append(row)

            latest_ids: set[int] = set()
            for group_rows in groups.values():
                best = max(
                    group_rows,
                    key=lambda row: (
                        version_key(row.get("sort_version") or row["version"]),
                        row.get("released_at") or "",
                        row["id"],
                    ),
                )
                latest_ids.add(best["id"])

            connection.execute(
                "UPDATE releases SET is_latest = 0 WHERE system_id = ?", (system_id,)
            )
            if latest_ids:
                placeholders = ",".join("?" for _ in latest_ids)
                connection.execute(
                    f"UPDATE releases SET is_latest = 1 WHERE id IN ({placeholders})",
                    tuple(latest_ids),
                )

    def queueable_latest(
        self,
        system_id: str,
        channels: list[str],
        variants: list[str],
        arches: list[str],
    ) -> list[dict[str, Any]]:
        if not channels or not variants or not arches:
            return []
        channel_marks = ",".join("?" for _ in channels)
        variant_marks = ",".join("?" for _ in variants)
        arch_marks = ",".join("?" for _ in arches)
        with self.connect() as connection:
            rows = connection.execute(
                f"SELECT * FROM releases WHERE system_id = ? AND is_latest = 1 "
                f"AND channel IN ({channel_marks}) AND variant IN ({variant_marks}) "
                f"AND arch IN ({arch_marks}) AND downloadable = 1 "
                "AND status NOT IN ('queued', 'downloading', 'verifying', 'ready') "
                "AND (status != 'error' OR attempts < 3) "
                "ORDER BY id",
                (system_id, *channels, *variants, *arches),
            ).fetchall()
        return [dict(row) for row in rows]

    def resume_pending(self) -> list[int]:
        with self.connect() as connection:
            connection.execute(
                "UPDATE releases SET status = 'queued', updated_at = ? "
                "WHERE status IN ('queued', 'downloading', 'verifying')",
                (utcnow(),),
            )
            rows = connection.execute(
                "SELECT id FROM releases WHERE status = 'queued' ORDER BY id"
            ).fetchall()
        return [int(row["id"]) for row in rows]

    def active_downloads(self) -> list[dict[str, Any]]:
        with self.connect() as connection:
            rows = connection.execute(
                "SELECT * FROM releases WHERE status IN ('queued', 'downloading', 'verifying') "
                "ORDER BY updated_at DESC"
            ).fetchall()
        return [dict(row) for row in rows]

    def ready_releases(self, limit: int = 200) -> list[dict[str, Any]]:
        with self.connect() as connection:
            rows = connection.execute(
                "SELECT * FROM releases WHERE status = 'ready' "
                "ORDER BY downloaded_at DESC, id DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [dict(row) for row in rows]

    def ready_group(
        self, system_id: str, channel: str, variant: str, arch: str
    ) -> list[dict[str, Any]]:
        with self.connect() as connection:
            rows = connection.execute(
                "SELECT * FROM releases WHERE system_id = ? AND channel = ? "
                "AND variant = ? AND arch = ? AND status = 'ready'",
                (system_id, channel, variant, arch),
            ).fetchall()
        result = [dict(row) for row in rows]
        result.sort(
            key=lambda row: version_key(row.get("sort_version") or row["version"]),
            reverse=True,
        )
        return result

    def failed_releases(self, limit: int = 50) -> list[dict[str, Any]]:
        with self.connect() as connection:
            rows = connection.execute(
                "SELECT * FROM releases WHERE status = 'error' ORDER BY updated_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [dict(row) for row in rows]

    def ready_by_system(self) -> dict[str, dict[str, Any]]:
        with self.connect() as connection:
            rows = connection.execute(
                "SELECT system_id, COUNT(*) AS count, COALESCE(SUM(size), 0) AS bytes, "
                "MAX(downloaded_at) AS last_download "
                "FROM releases WHERE status = 'ready' GROUP BY system_id"
            ).fetchall()
        return {row["system_id"]: dict(row) for row in rows}

    def release_counts_by_system(self) -> dict[str, int]:
        with self.connect() as connection:
            rows = connection.execute(
                "SELECT system_id, COUNT(*) AS count FROM releases GROUP BY system_id"
            ).fetchall()
        return {row["system_id"]: int(row["count"]) for row in rows}

    # -- events -------------------------------------------------------
    def log(self, level: str, message: str, system_id: str | None = None) -> None:
        with self.connect() as connection:
            connection.execute(
                "INSERT INTO events (ts, level, system_id, message) VALUES (?, ?, ?, ?)",
                (utcnow(), level, system_id, message[:2000]),
            )
            connection.execute(
                "DELETE FROM events WHERE id NOT IN "
                "(SELECT id FROM events ORDER BY id DESC LIMIT 3000)"
            )

    def events(self, limit: int = 100, system_id: str | None = None) -> list[dict[str, Any]]:
        with self.connect() as connection:
            if system_id:
                rows = connection.execute(
                    "SELECT * FROM events WHERE system_id = ? ORDER BY id DESC LIMIT ?",
                    (system_id, limit),
                ).fetchall()
            else:
                rows = connection.execute(
                    "SELECT * FROM events ORDER BY id DESC LIMIT ?", (limit,)
                ).fetchall()
        return [dict(row) for row in rows]

    # -- meta ---------------------------------------------------------
    def set_meta(self, key: str, value: str | None) -> None:
        with self.connect() as connection:
            connection.execute(
                "INSERT INTO meta (key, value) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (key, value),
            )

    def get_meta(self, key: str) -> str | None:
        with self.connect() as connection:
            row = connection.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
        return row["value"] if row else None

    def all_meta(self) -> dict[str, str]:
        with self.connect() as connection:
            rows = connection.execute("SELECT key, value FROM meta").fetchall()
        return {row["key"]: row["value"] for row in rows if row["value"] is not None}

    # -- statistics ---------------------------------------------------
    def stats(self) -> dict[str, Any]:
        with self.connect() as connection:
            row = connection.execute(
                "SELECT COUNT(*) AS total, "
                "COALESCE(SUM(CASE WHEN is_latest = 1 THEN 1 ELSE 0 END), 0) AS latest, "
                "COALESCE(SUM(CASE WHEN status = 'ready' THEN 1 ELSE 0 END), 0) AS ready, "
                "COALESCE(SUM(CASE WHEN status = 'ready' THEN size ELSE 0 END), 0) AS storage, "
                "COALESCE(SUM(CASE WHEN status = 'ready' AND verified = 1 THEN 1 ELSE 0 END), 0) AS verified "
                "FROM releases"
            ).fetchone()
            active = connection.execute(
                "SELECT COUNT(*) AS count FROM releases "
                "WHERE status IN ('queued', 'downloading', 'verifying')"
            ).fetchone()
        return {
            "releases": int(row["total"] or 0),
            "latest": int(row["latest"] or 0),
            "ready": int(row["ready"] or 0),
            "storage": int(row["storage"] or 0),
            "verified": int(row["verified"] or 0),
            "active": int(active["count"] or 0),
        }
