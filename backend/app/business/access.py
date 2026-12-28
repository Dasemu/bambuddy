"""Who may use the business module: administrators, and API keys given access.

An API key gets into the module only through two flags kept in the fork's own
table (``biz_api_key_access``), since upstream's ``api_keys`` table is never
altered: read, and manage (which includes read). Both are off until an
administrator turns them on for that key. The module belongs to
administrators, so a key also stops working here when its owner is no longer
one.

``READ`` and ``MANAGE`` look like upstream permissions so the MCP endpoint,
which builds its tools from the permissions each route checks, lists the
module's routes for the keys that may use them. They are not upstream
permissions: no user group can hold them.
"""

from typing import Annotated

from fastapi import Depends, Header, HTTPException
from fastapi.security import HTTPAuthorizationCredentials
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.business.models import BizApiKeyAccess
from backend.app.core import database
from backend.app.core.auth import (
    is_auth_enabled,
    require_admin_if_auth_enabled,
    resolve_apikey_owner,
    security,
    validated_api_key_from_request,
)
from backend.app.models.api_key import APIKey
from backend.app.models.user import User

READ = "business:read"
MANAGE = "business:manage"
BUSINESS_PERMISSIONS = frozenset({READ, MANAGE})

# At module level, not in the closure below: the MCP endpoint leaves out every
# route whose dependencies close over the admin check.
_check_admin = require_admin_if_auth_enabled()


async def key_access(db: AsyncSession, api_key: APIKey) -> BizApiKeyAccess | None:
    """The access row of ``api_key``.

    The prefix must match too: a key id can be given again to a later key,
    which must not inherit the access of a deleted one.
    """
    return (
        await db.execute(
            select(BizApiKeyAccess).where(
                BizApiKeyAccess.api_key_ref == api_key.id, BizApiKeyAccess.key_prefix == api_key.key_prefix
            )
        )
    ).scalar_one_or_none()


async def key_permissions(db: AsyncSession, api_key: APIKey, owner: User | None) -> frozenset[str]:
    """The module's permissions a key holds. ``owner`` is None for a key without one."""
    if owner is not None and not owner.is_admin:
        return frozenset()
    access = await key_access(db, api_key)
    if access is None:
        return frozenset()
    if access.can_manage:
        return BUSINESS_PERMISSIONS
    return frozenset({READ}) if access.can_read else frozenset()


def require_business(permission: str):
    """Dependency: an administrator, an API key holding ``permission``, or authentication off."""

    async def business_checker(
        credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(security)] = None,
        x_api_key: Annotated[str | None, Header(alias="X-API-Key")] = None,
    ) -> None:
        if not x_api_key and not (credentials and credentials.credentials.startswith("bb_")):
            await _check_admin(credentials=credentials, x_api_key=None)
            return
        async with database.async_session() as db:
            if not await is_auth_enabled(db):
                return
            api_key = await validated_api_key_from_request(credentials, x_api_key or None)
            if api_key is None:  # pragma: no cover - the helper raises 401 itself
                raise HTTPException(status_code=401, detail="Invalid API key")
            owner = await resolve_apikey_owner(db, api_key)
            if permission not in await key_permissions(db, api_key, owner):
                raise HTTPException(status_code=403, detail=f"API key does not have '{permission}' permission")

    return business_checker
