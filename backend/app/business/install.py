"""Hooks upstream calls to wire the business module into the app."""

import logging

from fastapi import FastAPI

from backend.app.business.config import block_upstream_updater
from backend.app.core.config import settings as app_settings

logger = logging.getLogger(__name__)


def install_business_module(app: FastAPI) -> None:
    """Add the module's middleware and routes. Call before the SPA catch-all."""
    from backend.app.business.api import router
    from backend.app.business.updater_guard import UpstreamUpdaterGuard

    app.add_middleware(UpstreamUpdaterGuard)
    app.include_router(router, prefix=app_settings.api_prefix)


async def business_startup() -> None:
    """Run after init_db(). Never raises: the app must start regardless."""
    try:
        from backend.app.business.migrations import run_migrations
        from backend.app.core.database import engine

        async with engine.begin() as conn:
            await run_migrations(conn)
    except Exception:
        logger.exception("Business module: schema migration failed")
    try:
        if block_upstream_updater():
            await _disable_upstream_update_checks()
    except Exception:
        logger.exception("Business module startup step failed")


async def _disable_upstream_update_checks() -> None:
    """Turn off upstream release checks so no 'update available' banner offers upstream."""
    from backend.app.api.routes.settings import get_setting, set_setting
    from backend.app.core.database import async_session

    async with async_session() as db:
        if await get_setting(db, "check_updates") != "false":
            await set_setting(db, "check_updates", "false")
            await db.commit()
            logger.info("Fork: upstream update checks disabled")
