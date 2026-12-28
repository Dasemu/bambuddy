"""The sidecar's HTTP interface, served inside the Bambuddy process.

Only reachable through ``client.local_engine_client``: it is not mounted on
Bambuddy's own server and opens no port.
"""

from __future__ import annotations

import asyncio
import shutil

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response
from starlette.datastructures import UploadFile

from backend.app.core.config import settings as app_settings
from backend.app.local_slicer.engine import FLAVORS, Engine, engine_version, find_engine
from backend.app.local_slicer.errors import EngineError
from backend.app.local_slicer.profiles import CATEGORIES, cached_bundled, resolve_profile
from backend.app.local_slicer.slicing import Slicer, SliceRequest, make_workdir, remove_workdir, safe_model_name

_OPTIONS = (
    "exportType",
    "plate",
    "arrange",
    "orient",
    "requestId",
    "filamentMap",
    "nozzleVolumeType",
    "filamentRemap",
    "noSlice",
    "bedType",
)


def _engine(flavor: str) -> Engine:
    engine = find_engine(flavor)
    if engine is None:
        name = "Bambu Studio" if flavor == FLAVORS[0] else "OrcaSlicer"
        raise EngineError(503, f"{name} is not installed on the Bambuddy server")
    return engine


def _files(form, name: str) -> list[UploadFile]:
    return [item for item in form.getlist(name) if isinstance(item, UploadFile)]


def create_engine_app() -> FastAPI:
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    slicer = Slicer()
    bundled: dict[str, tuple[str, dict]] = {}
    bundled_lock = asyncio.Lock()

    @app.exception_handler(EngineError)
    async def engine_error(_request: Request, exc: EngineError) -> JSONResponse:
        return JSONResponse({"message": exc.message, "details": exc.details}, status_code=exc.status)

    @app.get("/{flavor}/health")
    async def health(flavor: str) -> dict:
        engine = _engine(flavor)
        return {"status": "healthy", "checks": {"slicer": {"available": True, "version": engine_version(engine)}}}

    @app.get("/{flavor}/profiles/bundled")
    async def profiles_bundled(flavor: str) -> dict:
        engine = _engine(flavor)
        key = f"{engine.program}|{engine_version(engine)}"
        cache = app_settings.base_dir / "local-slicer" / f"presets-{engine.flavor}.json"
        async with bundled_lock:
            cached = bundled.get(flavor)
            if cached is None or cached[0] != key:
                cached = (key, await asyncio.to_thread(cached_bundled, engine.profiles, key, cache))
                bundled[flavor] = cached
        return cached[1]

    @app.post("/{flavor}/profiles/resolve")
    async def profiles_resolve(flavor: str, request: Request) -> dict:
        engine = _engine(flavor)
        body = await request.json()
        category, profile = body.get("category"), body.get("profile")
        if category not in CATEGORIES or not isinstance(profile, dict):
            raise EngineError(400, "A category and a profile object are required")
        return {"profile": await asyncio.to_thread(resolve_profile, profile, category, engine.profiles)}

    @app.get("/{flavor}/slice/progress/{request_id}")
    async def slice_progress(flavor: str, request_id: str) -> JSONResponse:
        entry = slicer.progress.get(request_id)
        return JSONResponse(entry) if entry else JSONResponse({"error": "not_found"}, status_code=404)

    @app.post("/{flavor}/slice")
    async def slice_model(flavor: str, request: Request) -> Response:
        engine = _engine(flavor)
        work = make_workdir()
        try:
            async with request.form() as form:
                models = _files(form, "file")
                if not models:
                    raise EngineError(400, "Model file is required for slicing")
                name = safe_model_name(models[0].filename or "model.3mf")
                path = work / "input" / name
                with path.open("wb") as target:
                    await asyncio.to_thread(shutil.copyfileobj, models[0].file, target, 1 << 20)
                printers, processes = _files(form, "printerProfile"), _files(form, "presetProfile")
                job = SliceRequest(
                    model=path,
                    filename=name,
                    printer=await printers[0].read() if printers else None,
                    process=await processes[0].read() if processes else None,
                    filaments=[await f.read() for f in _files(form, "filamentProfile")],
                    options={k: v for k in _OPTIONS if isinstance(v := form.get(k), str) and v},
                )
            result = await slicer.slice(engine, job, work)
        finally:
            await asyncio.to_thread(remove_workdir, work)
        return Response(
            result.content,
            media_type="application/octet-stream",
            headers={
                "X-Print-Time-Seconds": str(result.print_time),
                "X-Filament-Used-G": str(result.filament_g),
                "X-Filament-Used-Mm": str(result.filament_mm),
            },
        )

    return app
