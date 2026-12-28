"""ASGI middleware that turns off the upstream in-app updater.

Upstream's ``POST /updates/apply`` resets the checkout to an upstream release
tag, which would silently drop every fork change. The fork deploys through
``/business/system/deploy`` instead (see deploy.py and deploy/fork/).

``GET /updates/check`` answers "nothing new", whatever the ``check_updates`` setting
says (a restored backup can turn it on), so upstream's versions are never offered.
"""

import json

from starlette.types import ASGIApp, Receive, Scope, Send

from backend.app.business.config import block_upstream_updater
from backend.app.core.config import APP_VERSION, settings as app_settings

BLOCKED_DETAIL = (
    "This is a fork of Bambuddy: the upstream updater is disabled because it would "
    "overwrite the fork. Deploy with POST /api/v1/business/system/deploy instead."
)


class UpstreamUpdaterGuard:
    """While the block is on, answers 409 to upstream's update and "nothing new" to its check."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app
        prefix = f"{app_settings.api_prefix}/updates"
        self.answers = {
            ("POST", f"{prefix}/apply"): (409, {"detail": BLOCKED_DETAIL}),
            ("GET", f"{prefix}/check"): (
                200,
                {
                    "update_available": False,
                    "current_version": APP_VERSION,
                    "latest_version": None,
                    "message": "Update checks are disabled",
                },
            ),
        }

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        answer = None
        if scope["type"] == "http":
            answer = self.answers.get((scope.get("method", ""), scope.get("path", "").rstrip("/")))
        if answer is None or not block_upstream_updater():
            await self.app(scope, receive, send)
            return
        status, content = answer
        body = json.dumps(content).encode()
        headers = [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())]
        await send({"type": "http.response.start", "status": status, "headers": headers})
        await send({"type": "http.response.body", "body": body})
