"""Bambu Studio command-line behaviours that change a slice.

The first two are Bambuddy's #3825:

1. When every filament slot uses the same preset, the prime tower is dropped,
   unless the slot colours are passed.
2. A project saved by Bambu Studio before 2.0 loses its tree supports, unless
   it is marked as 2.0. A tower on a project still marked as older can run off
   the bed, so colours are only passed once the mark is right.
3. The objects of a 3MF without slicer settings are rearranged, unless told not to.
4. The plate is the Cool Plate unless the project or the command names another.
"""

from __future__ import annotations

import json
import logging
import os
import re
import shutil
import zipfile
from pathlib import Path

logger = logging.getLogger(__name__)

_MODEL_ENTRY = "3D/3dmodel.model"
_APPLICATION_RE = re.compile(rb"""(<metadata\s+name=["']Application["']\s*>\s*BambuStudio-)([^<]*?)(\s*</metadata>)""")
_COLOUR_RE = re.compile(r"^#[0-9a-fA-F]{6}([0-9a-fA-F]{2})?$")
# The mark is near the top of the file; the meshes after it can be huge.
_HEAD_BYTES = 256 * 1024


def _parse_version(raw: str) -> tuple[int, int, int] | None:
    """A version as Bambu Studio reads it: a fourth part folds into the third."""
    parts = raw.strip().split("+")[0].split("-")[0].split(".")
    if not 2 <= len(parts) <= 4 or not all(re.fullmatch(r"[0-9]+", p) for p in parts):
        return None
    numbers = [int(p) for p in parts] + [0] * (3 - len(parts))
    return numbers[0], numbers[1], numbers[2] if len(numbers) == 3 else numbers[2] * 100 + numbers[3]


def _stamp_project(path: Path, *, stamp: bool) -> bool:
    """Mark a pre-2.0 project as 2.0. Return whether it is (still) pre-2.0."""
    with zipfile.ZipFile(path) as src:
        if _MODEL_ENTRY not in src.namelist():
            return False
        with src.open(_MODEL_ENTRY) as model:
            head = model.read(_HEAD_BYTES)
        match = _APPLICATION_RE.search(head)
        if not match:
            return False
        version = _parse_version(match.group(2).decode("utf-8", "replace"))
        if version is not None and version >= (2, 0, 0):
            return False
        # Older than 1.5.9 also needs its objects moved, which the mark would skip.
        if not stamp or version is None or version < (1, 5, 9):
            return True
        patched = head[: match.start(2)] + b"02.00.00.00" + head[match.end(2) :]
        tmp = path.with_name(path.name + ".rewrite")
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED, compresslevel=1) as dst:
            for info in src.infolist():
                with src.open(info) as reader, dst.open(info.filename, "w", force_zip64=True) as writer:
                    if info.filename == _MODEL_ENTRY:
                        reader.read(len(head))
                        writer.write(patched)
                    shutil.copyfileobj(reader, writer, 1 << 20)
    os.replace(tmp, path)
    logger.info("Local slicer: marked an old Bambu Studio project as 2.0 to keep its supports")
    return False


def project_names_a_bed(model: Path) -> bool:
    if model.suffix.lower() != ".3mf":
        return False
    try:
        with zipfile.ZipFile(model) as archive:
            settings = json.loads(archive.read("Metadata/project_settings.config"))
        return bool(isinstance(settings, dict) and settings.get("curr_bed_type"))
    except (OSError, KeyError, ValueError, zipfile.BadZipFile):
        return False


def placed_in_editor(model: Path) -> bool:
    """Whether this is a plain 3MF from Bambuddy's 3D editor, whose objects are
    where the user put them. See PLAIN_APPLICATION in write3mf.ts."""
    if model.suffix.lower() != ".3mf":
        return False
    try:
        with zipfile.ZipFile(model) as archive, archive.open(_MODEL_ENTRY) as stream:
            return b'<metadata name="Application">Bambuddy Editor</metadata>' in stream.read(_HEAD_BYTES)
    except (OSError, KeyError, zipfile.BadZipFile):
        return False


def _slot_colours(filaments: list[dict]) -> list[str] | None:
    if len(filaments) < 2 or len({f.get("name") for f in filaments}) != 1:
        return None
    colours = []
    for profile in filaments:
        raw = profile.get("filament_colour")
        colour = raw[0] if isinstance(raw, list) and raw else raw
        if not isinstance(colour, str) or not _COLOUR_RE.match(colour):
            return None
        colours.append(colour)
    return colours


def apply_quirks(model: Path, filaments: list[dict], *, process_loaded: bool) -> list[str] | None:
    """Fix the project in place; return the slot colours to pass, or None."""
    if model.suffix.lower() != ".3mf":
        return None
    try:
        still_old = _stamp_project(model, stamp=process_loaded)
    except (OSError, zipfile.BadZipFile) as exc:
        logger.warning("Local slicer: could not check the project's version: %s", exc)
        return None
    return None if still_old else _slot_colours(filaments)
