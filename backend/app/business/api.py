"""HTTP routes of the business module, mounted under /api/v1/business."""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from backend.app.business import deploy
from backend.app.core.auth import require_admin_if_auth_enabled
from backend.app.models.user import User

router = APIRouter(prefix="/business", tags=["business"])

AdminUser = Annotated[User | None, Depends(require_admin_if_auth_enabled())]


class DeployRequest(BaseModel):
    ref: str = Field(default="main", description="Branch or tag of the fork to deploy")


@router.get("/system/deploy")
async def get_deploy_status(_user: AdminUser) -> dict[str, Any]:
    """State of the last fork deploy and any pending request."""
    return deploy.deploy_status()


@router.post("/system/deploy", status_code=202)
async def post_deploy(body: DeployRequest, user: AdminUser) -> dict[str, Any]:
    """Ask the host to deploy a branch or tag of the fork.

    Refused while authentication is off: a deploy restarts the service and must
    never be reachable anonymously.
    """
    # The admin dependency returns None only when authentication is disabled.
    if user is None:
        raise HTTPException(status_code=403, detail="Enable authentication to use the fork deploy endpoint.")
    try:
        request = deploy.request_deploy(body.ref, requested_by=user.username)
    except deploy.DeployError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return {"accepted": True, "request": request}
