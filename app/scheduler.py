from __future__ import annotations

import asyncio
import logging

from .config import Settings
from .sync import SyncManager

log = logging.getLogger("isoharbor.scheduler")


async def scheduler_loop(sync: SyncManager, settings: Settings) -> None:
    if settings.sync_on_startup:
        await asyncio.sleep(5)
        try:
            await sync.sync_all("startup")
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("Startup-Synchronisierung fehlgeschlagen")

    interval = max(15 * 60, int(settings.sync_interval_hours * 3600))
    while True:
        await asyncio.sleep(interval)
        try:
            await sync.sync_all("scheduler")
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("Geplante Synchronisierung fehlgeschlagen")
