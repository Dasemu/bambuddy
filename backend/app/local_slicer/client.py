"""How upstream's SlicerApiService reaches the engine: by a reserved address.

``http://local-slicer.invalid/<flavor>`` stands where a sidecar address would.
".invalid" never resolves (RFC 2606), so the address cannot reach another
machine even where this hook is not consulted.
"""

from __future__ import annotations

import httpx

from backend.app.local_slicer.engine import FLAVORS

_HOST = "local-slicer.invalid"
_client: httpx.AsyncClient | None = None


def local_engine_url(flavor: str) -> str:
    return f"http://{_HOST}/{flavor}"


def local_engine_client(base_url: str) -> httpx.AsyncClient | None:
    """The in-process client for the engine's own address, or None for any other."""
    global _client
    if base_url.rstrip("/") not in {local_engine_url(flavor) for flavor in FLAVORS}:
        return None
    if _client is None:
        from backend.app.local_slicer.app import create_engine_app

        _client = httpx.AsyncClient(transport=httpx.ASGITransport(app=create_engine_app()))
    return _client
