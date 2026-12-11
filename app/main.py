from __future__ import annotations

import asyncio
import logging
import shutil
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from . import __version__
from .api import router as api_router
from .catalog import load_catalog, ordered_systems
from .config import Settings, load_settings
from .downloads import DownloadManager
from .files import router as files_router
from .scheduler import scheduler_loop
from .security import is_admin
from .store import Store, utcnow
from .sync import SyncManager
from .templating import render
from .web import router as web_router

log = logging.getLogger("isoharbor")
BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"


def _configure_logging() -> None:
    if not logging.getLogger().handlers:
        logging.basicConfig(
            level=logging.INFO,
            format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
        )
    logging.getLogger("isoharbor").setLevel(logging.INFO)
    logging.getLogger("httpx").setLevel(logging.WARNING)


def create_app(settings: Settings | None = None) -> FastAPI:
    _configure_logging()
    app_settings = settings or load_settings()
    app_settings.ensure_dirs()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        catalog = load_catalog(app_settings.catalog_dir)
        systems = ordered_systems(catalog)
        store = Store(app_settings.data_dir / "isoharbor.db")
        store.init()
        store.seed_systems({system.id: system.arches[0].id for system in systems})

        client = httpx.AsyncClient(
            headers={"User-Agent": app_settings.user_agent},
            follow_redirects=True,
            timeout=httpx.Timeout(app_settings.http_timeout, connect=20.0),
            limits=httpx.Limits(max_connections=32, max_keepalive_connections=16),
        )
        downloads = DownloadManager(store, catalog, app_settings, client)
        sync = SyncManager(store, catalog, app_settings, client, downloads)

        app.state.settings = app_settings
        app.state.catalog = catalog
        app.state.systems = catalog
        app.state.store = store
        app.state.client = client
        app.state.downloads = downloads
        app.state.sync = sync
        app.state.started_at = utcnow()

        await downloads.start()
        scheduler_task: asyncio.Task | None = None
        if app_settings.scheduler_enabled:
            scheduler_task = asyncio.create_task(
                scheduler_loop(sync, app_settings), name="scheduler"
            )

        log.info(
            "ISO Harbor %s gestartet · %d Systeme · Daten: %s",
            __version__,
            len(systems),
            app_settings.data_dir,
        )
        if app_settings.admin_password_generated:
            log.warning("=" * 72)
            log.warning("ADMIN-INITIALPASSWORT: %s", app_settings.admin_password)
            log.warning("Es wurde gespeichert in: %s", app_settings.data_dir / "admin-password.txt")
            log.warning("=" * 72)
        else:
            log.info(
                "Admin-Passwort: gesetzt (Umgebungsvariable oder %s)",
                app_settings.data_dir / "admin-password.txt",
            )

        try:
            yield
        finally:
            if scheduler_task:
                scheduler_task.cancel()
                await asyncio.gather(scheduler_task, return_exceptions=True)
            await downloads.stop()
            await client.aclose()
            log.info("ISO Harbor beendet.")

    app = FastAPI(
        title="ISO Harbor",
        version=__version__,
        description="Self-hosted portal for tracking and mirroring operating system images.",
        lifespan=lifespan,
        docs_url="/api/docs",
        redoc_url=None,
        openapi_url="/api/openapi.json",
    )
    app.state.settings = app_settings

    if STATIC_DIR.is_dir():
        app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.headers.setdefault(
            "Content-Security-Policy",
            "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; "
            "script-src 'self' 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'; "
            "base-uri 'self'; form-action 'self'",
        )
        return response

    app.include_router(web_router)
    app.include_router(api_router)
    app.include_router(files_router)

    @app.get("/healthz")
    async def healthz():
        store: Store = app.state.store
        try:
            stats = store.stats()
        except Exception:  # noqa: BLE001
            return JSONResponse({"status": "error"}, status_code=503)
        free = shutil.disk_usage(app_settings.data_dir).free
        return {
            "status": "ok",
            "version": __version__,
            "systems": len(app.state.systems),
            "releases": stats["releases"],
            "ready": stats["ready"],
            "active": stats["active"],
            "free_bytes": free,
            "sync_running": app.state.sync.running if hasattr(app.state, "sync") else False,
        }

    @app.exception_handler(404)
    async def not_found(request: Request, exc):
        if request.url.path.startswith("/api/"):
            return JSONResponse({"detail": "Nicht gefunden"}, status_code=404)
        context = {
            "request": request,
            "is_admin": is_admin(request),
            "settings": app_settings,
            "not_found": "Diese Seite wurde nicht gefunden.",
        }
        return render(request, "404.html", context, status_code=404)

    return app


app = create_app()
