"""Find the slicers installed on this machine."""

from __future__ import annotations

import os
import re
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path

BAMBU = "bambu_studio"
ORCA = "orcaslicer"
FLAVORS = (BAMBU, ORCA)

# Path to a slicer program, for an install outside the usual folders.
ENV_PATHS = {BAMBU: "LOCAL_BAMBU_STUDIO_PATH", ORCA: "LOCAL_ORCASLICER_PATH"}
# Set to "false" to keep using a sidecar on a machine that also has a slicer.
ENV_ENABLED = "LOCAL_SLICER_ENABLED"

_WINDOWS_PATHS = {
    BAMBU: ("Bambu Studio/bambu-studio.exe",),
    ORCA: ("OrcaSlicer/orca-slicer.exe",),
}
_COMMANDS = {BAMBU: ("bambu-studio",), ORCA: ("orca-slicer", "orcaslicer")}


@dataclass(frozen=True)
class Engine:
    """An installed slicer: its program and the presets it ships with."""

    flavor: str
    program: Path
    profiles: Path  # resources/profiles/BBL

    @property
    def is_bambu(self) -> bool:
        return self.flavor == BAMBU


def _candidates(flavor: str) -> list[Path]:
    override = os.environ.get(ENV_PATHS[flavor], "").strip()
    if override:
        # An explicit path is the only one tried: falling back to another
        # install would hide a typo behind a slicer nobody chose.
        return [Path(override)]
    found: list[Path] = []
    if sys.platform == "win32":
        for root in ("ProgramFiles", "ProgramW6432", "ProgramFiles(x86)"):
            base = os.environ.get(root)
            if base:
                found += [Path(base) / tail for tail in _WINDOWS_PATHS[flavor]]
    for command in _COMMANDS[flavor]:
        path = shutil.which(command)
        if path:
            found.append(Path(path).resolve())
    return found


def find_engine(flavor: str) -> Engine | None:
    """The installed slicer of this flavor, or None. Checked on every call, so
    installing or updating the slicer needs no Bambuddy restart."""
    if flavor not in FLAVORS or os.environ.get(ENV_ENABLED, "").strip().lower() in ("false", "0", "no"):
        return None
    for program in _candidates(flavor):
        profiles = program.parent / "resources" / "profiles" / "BBL"
        if program.is_file() and profiles.is_dir():
            return Engine(flavor, program, profiles)
    return None


def engine_version(engine: Engine) -> str | None:
    """Version of the presets the slicer ships, which follows the program's own.

    Read from a file: asking the Windows program would open it.
    """
    try:
        text = (engine.profiles.parent / "BBL.json").read_text("utf-8")
    except OSError:
        return None
    match = re.search(r'"version"\s*:\s*"([^"]+)"', text)
    return match.group(1) if match else None
