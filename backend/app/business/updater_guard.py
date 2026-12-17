"""ASGI middleware that refuses the upstream in-app updater.

Upstream's ``POST /updates/apply`` resets the checkout to an upstream release
tag, which would silently drop every fork change. The fork deploys through
``/business/system/deploy`` instead (see deploy.py and deploy/fork/).
"""

import json

from starlette.types import ASGIApp, Receive, Scope, Send

from backend.app.business.config import block_upstream_updater
from backend.app.core.config import settings as app_settings

BLOCKED_DETAIL = (
    "This is a fork of Bambuddy: the upstream updater is disabled because it would "
    "overwrite the fork. Deploy with POST /api/v1/business/system/deploy instead."
)


class UpstreamUpdaterGuard:
    """Answers 409 to the upstream update endpoint while the block is on."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app
        self.blocked_path = f"{app_settings.api_prefix}/updates/apply"

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if (
            scope["type"] == "http"
            and scope.get("method") == "POST"
            and scope.get("path", "").rstrip("/") == self.blocked_path
            and block_upstream_updater()
        ):
            body = json.dumps({"detail": BLOCKED_DETAIL}).encode()
            await send(
                {
                    "type": "http.response.start",
                    "status": 409,
                    "headers": [
                        (b"content-type", b"application/json"),
                        (b"content-length", str(len(body)).encode()),
                    ],
                }
            )
            await send({"type": "http.response.body", "body": body})
            return
        await self.app(scope, receive, send)
