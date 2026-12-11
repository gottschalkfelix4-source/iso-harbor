from __future__ import annotations

import logging
import os
import secrets
from dataclasses import dataclass
from pathlib import Path

log = logging.getLogger("isoharbor.config")

BASE_DIR = Path(__file__).resolve().parent.parent


def _env_bool(name: str, default: bool) -> bool:
    value = os.environ.get(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on", "ja"}


def _env_float(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, default))
    except (TypeError, ValueError):
        return default


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, default))
    except (TypeError, ValueError):
        return default


@dataclass(frozen=True)
class Settings:
    data_dir: Path
    catalog_dir: Path
    admin_password: str
    admin_password_generated: bool
    session_secret: str
    sync_interval_hours: float
    sync_on_startup: bool
    scheduler_enabled: bool
    download_workers: int
    min_free_gb: float
    require_checksum: bool
    user_agent: str
    github_token: str | None
    http_timeout: float
    secure_cookies: bool
    max_sync_concurrency: int
    public_url: str

    @property
    def images_dir(self) -> Path:
        return self.data_dir / "isos"

    def ensure_dirs(self) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.images_dir.mkdir(parents=True, exist_ok=True)


def _load_dotenv(path: Path) -> None:
    """Load a simple KEY=VALUE .env file without an extra dependency."""

    if not path.is_file():
        return
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return
    for raw_line in lines:
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip()
        if value and value[0] in {"'", '"'} and value[-1] == value[0]:
            value = value[1:-1]
        if key and key not in os.environ:
            os.environ[key] = value


def _load_or_create_secret(path: Path, name: str) -> tuple[str, bool]:
    if path.exists():
        value = path.read_text(encoding="utf-8").strip()
        if value:
            return value, False
    path.parent.mkdir(parents=True, exist_ok=True)
    value = secrets.token_urlsafe(24)
    path.write_text(value + "\n", encoding="utf-8")
    try:
        path.chmod(0o600)
    except OSError:
        pass
    log.warning("Neues Geheimnis erzeugt: %s (%s)", path, name)
    return value, True


def load_settings() -> Settings:
    _load_dotenv(BASE_DIR / ".env")
    data_dir = Path(os.environ.get("ISO_DATA_DIR", BASE_DIR / "data")).expanduser().resolve()
    catalog_dir = Path(
        os.environ.get("ISO_CATALOG_DIR", BASE_DIR / "catalog" / "systems")
    ).resolve()
    data_dir.mkdir(parents=True, exist_ok=True)

    generated = False
    password = os.environ.get("ADMIN_PASSWORD", "").strip()
    if not password:
        password_file = data_dir / "admin-password.txt"
        if password_file.exists():
            password = password_file.read_text(encoding="utf-8").strip()
        if not password:
            password = secrets.token_urlsafe(12)
            password_file.write_text(password + "\n", encoding="utf-8")
            try:
                password_file.chmod(0o600)
            except OSError:
                pass
            generated = True

    session_secret, _ = _load_or_create_secret(data_dir / "session.key", "Session-Cookie")

    return Settings(
        data_dir=data_dir,
        catalog_dir=catalog_dir,
        admin_password=password,
        admin_password_generated=generated,
        session_secret=session_secret,
        sync_interval_hours=max(0.25, _env_float("SYNC_INTERVAL_HOURS", 6.0)),
        sync_on_startup=_env_bool("SYNC_ON_STARTUP", True),
        scheduler_enabled=_env_bool("SCHEDULER_ENABLED", True),
        download_workers=max(1, _env_int("DOWNLOAD_WORKERS", 2)),
        min_free_gb=max(0.0, _env_float("MIN_FREE_GB", 5.0)),
        require_checksum=_env_bool("REQUIRE_CHECKSUM", True),
        user_agent=os.environ.get(
            "ISO_USER_AGENT", "ISO-Harbor/0.1 (+https://github.com/iso-harbor/iso-harbor)"
        ),
        github_token=os.environ.get("GITHUB_TOKEN") or None,
        http_timeout=max(5.0, _env_float("HTTP_TIMEOUT", 45.0)),
        secure_cookies=_env_bool("SECURE_COOKIES", False),
        max_sync_concurrency=max(1, _env_int("SYNC_CONCURRENCY", 3)),
        public_url=os.environ.get("PUBLIC_URL", "http://localhost:8080").rstrip("/"),
    )
