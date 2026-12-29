"""Upload links handed out and not used yet.

Kept in memory: Bambuddy runs as one process, and a restart only means asking
for a new link.
"""

import secrets
import time
from dataclasses import dataclass

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from backend.app.core.auth import ApiKeyActor, is_auth_enabled, resolve_apikey_owner, usable_api_key_prefix
from backend.app.core.permissions import Permission
from backend.app.models.api_key import APIKey
from backend.app.models.user import User

LIFETIME_SECONDS = 600


@dataclass(frozen=True)
class UploadGrant:
    filename: str
    folder_id: int | None
    expires: float  # time.monotonic()
    user_id: int | None = None
    api_key_id: int | None = None
    key_prefix: str | None = None


_grants: dict[str, UploadGrant] = {}


def create(actor: User | ApiKeyActor | None, filename: str, folder_id: int | None) -> str:
    now = time.monotonic()
    for token in [t for t, g in _grants.items() if g.expires <= now]:
        del _grants[token]
    key = actor.api_key if isinstance(actor, ApiKeyActor) else None
    token = secrets.token_urlsafe(24)
    _grants[token] = UploadGrant(
        filename=filename,
        folder_id=folder_id,
        expires=now + LIFETIME_SECONDS,
        user_id=actor.id if isinstance(actor, User) else None,
        api_key_id=key.id if key else None,
        key_prefix=key.key_prefix if key else None,
    )
    return token


def take(token: str) -> UploadGrant | None:
    """The grant of ``token``, which nobody else can take from now on."""
    grant = _grants.pop(token, None)
    return grant if grant is not None and grant.expires > time.monotonic() else None


def give_back(token: str, grant: UploadGrant) -> None:
    _grants[token] = grant


async def current_actor(db: AsyncSession, grant: UploadGrant) -> User | ApiKeyActor | None:
    """Who asked for the link, if they may still upload. Raises 403 otherwise."""
    if not await is_auth_enabled(db):
        return None
    actor: User | ApiKeyActor | None = None
    if grant.api_key_id is not None:
        if await usable_api_key_prefix(db, grant.api_key_id) == grant.key_prefix:
            api_key = await db.get_one(APIKey, grant.api_key_id)
            actor = ApiKeyActor(api_key, await resolve_apikey_owner(db, api_key))
    elif grant.user_id is not None:
        query = select(User).where(User.id == grant.user_id, User.is_active.is_(True))
        actor = await db.scalar(query.options(selectinload(User.groups)))
    if actor is None or not actor.has_permission(Permission.LIBRARY_UPLOAD.value):
        raise HTTPException(status_code=403, detail="Whoever asked for this link may no longer upload")
    return actor
