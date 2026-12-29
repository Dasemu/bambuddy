"""HTTP routes of the file links, mounted under /api/v1/file-links.

The first three become MCP tools; their docstrings are what an assistant reads.
Downloads reuse upstream's slicer links (five minutes, bound to one file).
"""

import ipaddress
import shlex
import tempfile
from typing import Annotated
from urllib.parse import quote, urlsplit

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from backend.app.api.routes.archives import create_archive_slicer_token
from backend.app.api.routes.library import create_library_slicer_token, upload_file
from backend.app.api.routes.settings import get_setting
from backend.app.core.auth import (
    SLICER_TOKEN_EXPIRE_MINUTES,
    ApiKeyActor,
    RequestActor,
    RequestPrinterScope,
    require_ownership_permission,
    require_permission_if_auth_enabled,
)
from backend.app.core.config import settings as app_settings
from backend.app.core.database import get_db
from backend.app.core.permissions import Permission
from backend.app.core.printer_scope import PrinterScope
from backend.app.file_links import grants
from backend.app.models.archive import PrintArchive
from backend.app.models.library import LibraryFile
from backend.app.models.user import User
from backend.app.schemas.library import FileUploadResponse
from backend.app.services.library_folder_access import get_writable_folder
from backend.app.utils.filename import InvalidFilenameError, validate_print_filename

router = APIRouter(prefix="/file-links", tags=["file-links"])

Db = Annotated[AsyncSession, Depends(get_db, scope="function")]
OwnershipResult = tuple[User | ApiKeyActor | None, bool]

MAX_UPLOAD_BYTES = 500 * 1024 * 1024


class FileLink(BaseModel):
    url: str
    filename: str
    expires_in_seconds: int
    command: str = Field(description="A curl command that uses the link. The link needs no API key.")


class UploadLinkIn(BaseModel):
    filename: str = Field(min_length=1, max_length=255, description="Name in the library, with its extension")
    folder_id: int | None = Field(default=None, description="Library folder; leave out for the top level")


def _is_public(url: str) -> bool:
    """Whether the host of ``url`` is a domain name or address of the internet, not of a local network."""
    host = urlsplit(url).hostname or ""
    try:
        return ipaddress.ip_address(host).is_global
    except ValueError:
        return "." in host and not host.endswith((".local", ".lan", ".home", ".internal", ".home.arpa"))


async def _link(db: AsyncSession, request: Request, path: str) -> str:
    """``path`` as an absolute address the caller can reach.

    That is the address the caller used, unless a proxy hid it behind a local
    one: then the External URL setting, if there is one.
    """
    scheme = request.headers.get("x-forwarded-proto", request.url.scheme).split(",")[0].strip()
    host = request.headers.get("x-forwarded-host") or request.headers.get("host") or request.url.netloc
    base = f"{scheme}://{host.split(',')[0].strip()}"
    external = (await get_setting(db, "external_url") or "").strip().rstrip("/")
    if external and (not _is_public(base) or urlsplit(external).netloc == urlsplit(base).netloc):
        base = external  # the same address too: the setting knows about https
    return f"{base}{app_settings.api_prefix}{path}"


def _download(url: str, filename: str) -> FileLink:
    return FileLink(
        url=url,
        filename=filename,
        expires_in_seconds=SLICER_TOKEN_EXPIRE_MINUTES * 60,
        command=f"curl -fsSL -o {shlex.quote(filename)} {shlex.quote(url)}",
    )


@router.post("/library/{file_id}", response_model=FileLink)
async def create_library_download_link(
    file_id: int,
    request: Request,
    db: Db,
    auth_result: OwnershipResult = Depends(
        require_ownership_permission(Permission.LIBRARY_READ_ALL, Permission.LIBRARY_READ_OWN)
    ),
):
    """Download a file of the library (3MF, STL, G-code...): returns a link valid for 5 minutes
    and the curl command that fetches it, with no API key. Get file_id from list_files."""
    minted = await create_library_slicer_token(file_id, db, auth_result)
    file = await db.get_one(LibraryFile, file_id)
    path = f"/library/files/{file_id}/dl/{minted['token']}/{quote(file.filename, safe='')}"
    return _download(await _link(db, request, path), file.filename)


@router.post("/archives/{archive_id}", response_model=FileLink)
async def create_archive_download_link(
    archive_id: int,
    request: Request,
    db: Db,
    auth_result: OwnershipResult = Depends(
        require_ownership_permission(Permission.ARCHIVES_READ_ALL, Permission.ARCHIVES_READ_OWN)
    ),
    printer_scope: PrinterScope = RequestPrinterScope,
):
    """Download the 3MF of an archived print: returns a link valid for 5 minutes and the curl
    command that fetches it, with no API key."""
    minted = await create_archive_slicer_token(archive_id, db, auth_result, printer_scope)
    archive = await db.get_one(PrintArchive, archive_id)
    path = f"/archives/{archive_id}/dl/{minted['token']}/{quote(archive.filename, safe='')}"
    return _download(await _link(db, request, path), archive.filename)


@router.post("/upload", response_model=FileLink)
async def create_library_upload_link(
    body: UploadLinkIn,
    request: Request,
    db: Db,
    _user: User | None = Depends(require_permission_if_auth_enabled(Permission.LIBRARY_UPLOAD)),
    actor: User | ApiKeyActor | None = RequestActor,
):
    """Upload a file to the library (3MF, STL, G-code...): returns a link valid for 10 minutes
    and one file, and the curl command that sends the file to it, with no API key. Run the command
    where the file is, with its path. The answer to the upload holds the new file's id. An existing
    file of the same name is kept: the upload is always a new file."""
    try:
        validate_print_filename(body.filename)
    except InvalidFilenameError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if body.folder_id is not None:
        await get_writable_folder(db, body.folder_id, actor)
    token = grants.create(actor, body.filename, body.folder_id)
    # "/dl/" is what lets a request without credentials past main.py's auth middleware.
    url = await _link(db, request, f"/file-links/dl/{token}/{quote(body.filename, safe='')}")
    return FileLink(
        url=url,
        filename=body.filename,
        expires_in_seconds=grants.LIFETIME_SECONDS,
        command=f"curl -fsS -T {shlex.quote(body.filename)} {shlex.quote(url)}",
    )


@router.put("/dl/{token}/{filename}", response_model=FileUploadResponse, include_in_schema=False)
async def receive_linked_upload(token: str, filename: str, request: Request, db: Db):
    """Take the file of an upload link. The token in the path is the credential."""
    grant = grants.take(token)
    if grant is None:
        raise HTTPException(status_code=403, detail="Invalid, used or expired upload link")
    try:
        actor = await grants.current_actor(db, grant)
        with tempfile.SpooledTemporaryFile(max_size=8 * 1024 * 1024) as spool:
            size = 0
            async for chunk in request.stream():
                size += len(chunk)
                if size > MAX_UPLOAD_BYTES:
                    raise HTTPException(status_code=413, detail="The file is larger than 500 MB")
                await run_in_threadpool(spool.write, chunk)
            if size == 0:
                raise HTTPException(status_code=400, detail="The upload is empty")
            spool.seek(0)
            return await upload_file(
                file=UploadFile(spool, size=size, filename=grant.filename),  # pyright: ignore[reportArgumentType]
                folder_id=grant.folder_id,
                generate_stl_thumbnails=True,
                clears_plate=False,
                db=db,
                current_user=None,
                actor=actor,
            )
    except BaseException:
        grants.give_back(token, grant)  # a failed upload can be tried again until the link expires
        raise


def install_file_links(app: FastAPI) -> None:
    """Add the routes. Call before the SPA catch-all."""
    app.include_router(router, prefix=app_settings.api_prefix)
