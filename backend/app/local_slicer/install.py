"""Make the installed slicer Bambuddy's default place to slice."""

from __future__ import annotations

import logging

from backend.app.core.config import settings as app_settings
from backend.app.core.tasks import spawn_background_task
from backend.app.local_slicer.client import local_engine_client, local_engine_url
from backend.app.local_slicer.engine import BAMBU, ORCA, find_engine

logger = logging.getLogger(__name__)

# Upstream config field holding each slicer's fallback sidecar address.
_URL_FIELDS = {BAMBU: "bambu_studio_api_url", ORCA: "slicer_api_url"}
_ENABLED_ONCE_KEY = "fork_local_slicer_enabled"


async def local_slicer_startup() -> None:
    """Run after init_db(). Never raises: the app must start regardless."""
    try:
        found = [flavor for flavor in _URL_FIELDS if _use_engine(flavor)]
        if found:
            await _enable_once(found)
            for flavor in found:
                spawn_background_task(_warm_up(flavor), name=f"local-slicer-warm-up-{flavor}")
    except Exception:
        logger.exception("Local slicer: startup step failed")


def _use_engine(flavor: str) -> bool:
    """Point the fallback address at the engine. An address the user set, in
    the environment or in Settings, still wins."""
    engine = find_engine(flavor)
    field = _URL_FIELDS[flavor]
    if engine is None or field in app_settings.model_fields_set:
        return False
    # Assigning marks the field as set by the user; undo that.
    setattr(app_settings, field, local_engine_url(flavor))
    app_settings.model_fields_set.discard(field)
    logger.info("Local slicer: using %s", engine.program)
    return True


async def _enable_once(found: list[str]) -> None:
    """Turn on slicing inside Bambuddy the first time a slicer is found. Only
    once: turning it off in Settings afterwards is respected."""
    from backend.app.api.routes.settings import get_setting, set_setting
    from backend.app.core.database import async_session

    async with async_session() as db:
        if await get_setting(db, _ENABLED_ONCE_KEY) == "true":
            return
        preferred = await get_setting(db, "preferred_slicer") or BAMBU
        if preferred not in found:
            return
        await set_setting(db, "use_slicer_api", "true")
        await set_setting(db, _ENABLED_ONCE_KEY, "true")
        await db.commit()
        logger.info("Local slicer: slicing inside Bambuddy turned on")


async def _warm_up(flavor: str) -> None:
    """Read the slicer's presets now, so the first Slice dialog does not wait."""
    url = local_engine_url(flavor)
    client = local_engine_client(url)
    if client is not None:
        await client.get(f"{url}/profiles/bundled")
