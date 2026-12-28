"""Fork-only local slicing engine: slices with the Bambu Studio (or OrcaSlicer)
installed on this machine, with no window and no Docker sidecar.

Upstream slices through an HTTP sidecar (see slicer-api/README.md), which is a
Linux container. This package answers the same requests inside the Bambuddy
process, so everything upstream built on top of the sidecar (Slice dialog,
pipelines, previews, progress) works unchanged. See docs/fork-editor-slicer.md.
"""

from backend.app.local_slicer.client import local_engine_client, local_engine_url
from backend.app.local_slicer.install import local_slicer_startup

__all__ = ["local_engine_client", "local_engine_url", "local_slicer_startup"]
