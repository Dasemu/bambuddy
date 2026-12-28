"""Run one slice with the installed slicer's command line."""

from __future__ import annotations

import asyncio
import json
import logging
import re
import shutil
import subprocess
import sys
import tempfile
import time
import zipfile
from collections.abc import Iterator
from contextlib import suppress
from dataclasses import dataclass, field
from pathlib import Path

import psutil

from backend.app.local_slicer.engine import Engine
from backend.app.local_slicer.errors import EngineError
from backend.app.local_slicer.profiles import cli_printer, default_bed_type, load_index, prepare_profile
from backend.app.local_slicer.quirks import apply_quirks, placed_in_editor, project_names_a_bed

logger = logging.getLogger(__name__)

MAX_FILAMENTS = 16
_POLL_SECONDS = 0.25
# A finished slice's progress stays readable this long, for the caller's last poll.
_PROGRESS_GRACE_SECONDS = 30.0
_LOG_TAIL = 4096
_FLOWS = {"standard": "Standard", "high flow": "High Flow"}
_COLOUR_RE = re.compile(r"^#[0-9a-fA-F]{6}([0-9a-fA-F]{2})?$")


# --- Progress ----------------------------------------------------------------


class ProgressStore:
    """Signs of life of the running slices, by request id.

    The slicer reports its percentage only on Linux, so what is published is
    that it is working: ``updated_at`` moves while the program uses the CPU.
    Bambuddy gives up on a slice whose progress stops changing (#2730), so a
    hung program is still noticed and a long slice is left to finish.
    """

    def __init__(self) -> None:
        self._entries: dict[str, dict] = {}
        self._expires: dict[str, float] = {}

    def touch(self, request_id: str | None) -> None:
        if not request_id:
            return
        now = time.monotonic()
        for old in [key for key, at in self._expires.items() if at < now]:
            self._entries.pop(old, None)
            del self._expires[old]
        self._expires.pop(request_id, None)
        self._entries[request_id] = {
            "stage": "",
            "total_percent": 0,
            "plate_percent": 0,
            "plate_index": 0,
            "plate_count": 0,
            "updated_at": time.time_ns() // 1_000_000,
        }

    def finish(self, request_id: str | None) -> None:
        if request_id:
            self._expires[request_id] = time.monotonic() + _PROGRESS_GRACE_SECONDS

    def get(self, request_id: str) -> dict | None:
        if self._expires.get(request_id, float("inf")) < time.monotonic():
            return None
        return self._entries.get(request_id)


# --- The request -------------------------------------------------------------


@dataclass
class SliceRequest:
    model: Path
    filename: str
    printer: bytes | None = None
    process: bytes | None = None
    filaments: list[bytes] = field(default_factory=list)
    options: dict[str, str] = field(default_factory=dict)

    @property
    def export_3mf(self) -> bool:
        return self.options.get("exportType") == "3mf"


@dataclass
class SliceOutput:
    content: bytes
    filename: str
    print_time: int
    filament_g: float
    filament_mm: float


def _split(raw: str | None) -> list[str]:
    return [part.strip() for part in re.split(r"[,;]", raw or "") if part.strip()]


def _remap_args(raw: str, filament_paths: list[str]) -> tuple[list[str], list[str]]:
    """Arguments that renumber a project's filament slots (#3919), and its colours."""

    def bad(why: str) -> EngineError:
        return EngineError(400, "Invalid filamentRemap", why)

    try:
        remap = json.loads(raw)
    except ValueError as exc:
        raise bad("not JSON") from exc
    if not isinstance(remap, dict):
        raise bad("not an object")
    texts = ("colours", "components", "ratios", "gradientRange", "gradientCurve")
    flags = ("isMixed", "gradient")
    for keys, kind in ((texts, str), (flags, bool)):
        for key in keys:
            if not isinstance(remap.get(key), list) or not all(isinstance(v, kind) for v in remap[key]):
                raise bad(f"{key} is missing or has the wrong type")
    slots = len(remap["colours"])
    old_to_new = remap.get("oldToNew")
    if any(len(remap[key]) != slots for key in (*texts, *flags)):
        raise bad(f"every per-slot list must have {slots} entries")
    if not all(_COLOUR_RE.match(c) for c in remap["colours"]):
        raise bad("colours must be #RRGGBB or #RRGGBBAA")
    if not isinstance(old_to_new, list) or not all(type(n) is int and 1 <= n <= slots for n in old_to_new):
        raise bad(f"oldToNew must map every slot to 1..{slots}")
    if len(filament_paths) > slots:
        raise bad(f"{len(filament_paths)} filament profiles for {slots} slots")

    def bools(values: list[bool]) -> str:
        return ",".join("1" if v else "0" for v in values)

    args = [
        "--load-defaultfila",
        "--filament-mixed-components",
        ";".join(remap["components"]),
        "--filament-mixed-sublayer-ratios",
        ";".join(remap["ratios"]),
        "--filament-mixed-gradient-range",
        ";".join(remap["gradientRange"]),
    ]
    if any(remap["gradientCurve"]):
        args += ["--filament-mixed-gradient-curve", ";".join(remap["gradientCurve"])]
    args += [
        f"--filament-is-mixed={bools(remap['isMixed'])}",
        f"--filament-mixed-gradient={bools(remap['gradient'])}",
        "--old-to-new-filament-map",
        ",".join(str(n) for n in old_to_new),
    ]
    return args, remap["colours"]


def build_args(
    request: SliceRequest,
    *,
    printer: str | None,
    process: str | None,
    filaments: list[str],
    colours: list[str] | None,
    output: Path,
) -> list[str]:
    """The slicer's command line for ``request``, without the program."""
    options = request.options
    no_slice = options.get("noSlice") in ("true", "1")
    if no_slice and not request.export_3mf:
        raise EngineError(400, "noSlice needs exportType 3mf")
    plate = options.get("plate", "1")
    if not re.fullmatch(r"[0-9]{1,4}", plate):
        raise EngineError(400, f'Invalid plate "{plate}"')
    extruders = _split(options.get("filamentMap"))
    if not all(re.fullmatch(r"[1-9][0-9]*", e) for e in extruders):
        raise EngineError(400, "Invalid filamentMap", "Expected one extruder number per filament")
    flows = [_FLOWS.get(f.lower()) for f in _split(options.get("nozzleVolumeType"))]
    if None in flows:
        raise EngineError(400, "Invalid nozzleVolumeType", 'Expected "Standard" or "High Flow" per extruder')

    args: list[str] = []
    if request.export_3mf:
        args += ["--export-3mf", "result.3mf"]
    if not no_slice:
        args += ["--slice", plate]
    for flag in ("arrange", "orient"):
        if options.get(flag):
            args += [f"--{flag}", "0" if options[flag] in ("false", "0") else "1"]
    if printer and process:
        args += ["--load-settings", f"{printer};{process}"]
    remap_args: list[str] = []
    loaded = list(filaments)
    if options.get("filamentRemap"):
        remap_args, colours = _remap_args(options["filamentRemap"], filaments)
        # Mixed slots have no preset of their own: an empty entry each.
        loaded += [""] * (len(colours) - len(filaments))
    if filaments:
        args += ["--load-filaments", ";".join(loaded)]
    if colours:
        args += ["--filament-colour", ";".join(colours)]
    args += remap_args
    if extruders:
        args += ["--filament-map", ",".join(extruders), "--filament-map-mode", "Manual"]
    if flows:
        args += ["--nozzle-volume-type", ",".join(f for f in flows if f)]
    if options.get("bedType"):
        args += ["--curr-bed-type", options["bedType"]]
    return [*args, "--allow-newer-file", "--outputdir", str(output), str(request.model)]


# --- What the slicer wrote ---------------------------------------------------

_TIME_RE = re.compile(
    r"(?:total estimated time:|; estimated printing time \(normal mode\) =)[ \t]*"
    r"(?:(\d+)d[ \t]*)?(?:(\d+)h[ \t]*)?(?:(\d+)m[ \t]*)?(?:(\d+)s)?",
    re.IGNORECASE,
)
_NUMBERS = r"(\d+(?:\.\d+)?(?:[ \t]*,[ \t]*\d+(?:\.\d+)?)*)"
_GRAMS_RE = re.compile(r"; (?:filament used \[g\] =|total filament weight \[g\][ \t]*:)[ \t]*" + _NUMBERS)
_MM_RE = re.compile(r"; (?:filament used \[mm\] =|total filament length \[mm\][ \t]*:)[ \t]*" + _NUMBERS)
_GCODE_EDGE = 512 * 1024


def _edges(stream) -> str:
    """Start and end of a G-code, where the totals are, without holding all of it."""
    head = stream.read(_GCODE_EDGE)
    tail = b""
    while chunk := stream.read(_GCODE_EDGE):
        tail = (tail + chunk)[-_GCODE_EDGE:]
    return (head + b"\n" + tail).decode("utf-8", "replace")


def _gcode_texts(path: Path) -> Iterator[str]:
    if path.suffix.lower() == ".gcode":
        with path.open("rb") as stream:
            yield _edges(stream)
        return
    with zipfile.ZipFile(path) as archive:
        for name in archive.namelist():
            if name.endswith(".gcode"):
                with archive.open(name) as stream:
                    yield _edges(stream)


def _total(pattern: re.Pattern[str], text: str) -> float:
    match = pattern.search(text)
    return sum(float(v) for v in match.group(1).split(",")) if match else 0.0


def read_totals(path: Path) -> tuple[int, float, float]:
    """(seconds, grams, millimetres) of a sliced file, all plates added up."""
    seconds, grams, length = 0, 0.0, 0.0
    try:
        for text in _gcode_texts(path):
            if match := _TIME_RE.search(text):
                days, hours, minutes, secs = (int(v or 0) for v in match.groups())
                seconds += days * 86400 + hours * 3600 + minutes * 60 + secs
            grams += _total(_GRAMS_RE, text)
            length += _total(_MM_RE, text)
    except (OSError, zipfile.BadZipFile) as exc:
        logger.warning("Local slicer: could not read the totals of %s: %s", path.name, exc)
    return seconds, round(grams, 2), round(length, 2)


# --- Running it --------------------------------------------------------------


def _spawn(command: list[str], log, cwd: Path) -> subprocess.Popen:
    if sys.platform == "win32":
        # No window, and behind the printer connections for the CPU.
        flags = subprocess.CREATE_NO_WINDOW | subprocess.BELOW_NORMAL_PRIORITY_CLASS
        return subprocess.Popen(  # noqa: S603 - installed slicer, list of arguments
            command, stdin=subprocess.DEVNULL, stdout=log, stderr=log, cwd=cwd, creationflags=flags
        )
    process = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=log, stderr=log, cwd=cwd)  # noqa: S603
    with suppress(psutil.Error, OSError):
        psutil.Process(process.pid).nice(10)
    return process


def _tree(pid: int) -> list[psutil.Process]:
    try:
        root = psutil.Process(pid)
        return [root, *root.children(recursive=True)]
    except psutil.Error:
        return []


def _cpu_seconds(pid: int) -> float:
    total = 0.0
    for process in _tree(pid):
        with suppress(psutil.Error):
            times = process.cpu_times()
            total += times.user + times.system
    return total


def _kill(process: subprocess.Popen) -> None:
    for member in reversed(_tree(process.pid)):
        with suppress(psutil.Error):
            member.kill()
    with suppress(subprocess.TimeoutExpired):
        process.wait(timeout=10)


async def _run(command: list[str], log_path: Path, progress: ProgressStore, request_id: str | None) -> int:
    with log_path.open("wb") as log:
        process = _spawn(command, log, log_path.parent)
        try:
            last_cpu = -1.0
            next_check = 0.0
            while (code := process.poll()) is None:
                if time.monotonic() >= next_check:
                    next_check = time.monotonic() + 1.0
                    cpu = _cpu_seconds(process.pid)
                    if cpu != last_cpu:
                        last_cpu = cpu
                        progress.touch(request_id)
                await asyncio.sleep(_POLL_SECONDS)
            return code
        finally:
            # Also when the request is cancelled (stall timeout, shutdown).
            if process.poll() is None:
                _kill(process)


def _log_tail(path: Path) -> str:
    try:
        text = path.read_bytes().decode("utf-8", "replace").strip()
    except OSError:
        return ""
    return text[-_LOG_TAIL:]


def _failure(code: int, output: Path, log_path: Path) -> EngineError:
    details = f"exit code {code}"
    if log := _log_tail(log_path):
        details += f"\n{log}"
    try:
        reason = json.loads((output / "result.json").read_text("utf-8")).get("error_string")
    except (OSError, ValueError, AttributeError):
        reason = None
    if reason:
        return EngineError(500, f"Slicing failed with error from slicer: {reason}", details)
    return EngineError(500, "Failed to slice the model", details)


def safe_model_name(filename: str) -> str:
    """A name that is valid on Windows. Kept close to the original, because
    the slicer names an STL's object after its file."""
    name = re.sub(r'[\x00-\x1f<>:"/\\|?*]', "_", filename).strip(" .") or "model"
    path = Path(name)
    return f"{path.stem[:120]}{path.suffix[:10]}"


def _prepare(engine: Engine, request: SliceRequest, work: Path) -> tuple[list[str], Path]:
    """Write the presets and return the command. Blocking: runs in a thread."""
    inputs, output = work / "input", work / "output"
    output.mkdir()
    index = load_index(engine.profiles)

    def write(name: str, profile: dict) -> str:
        path = inputs / name
        path.write_text(json.dumps(profile, ensure_ascii=False), "utf-8")
        return str(path)

    printer = process = None
    printer_profile: dict | None = None
    process_profile: dict | None = None
    if request.printer:
        printer_profile = prepare_profile(request.printer, "machine", engine.profiles, index)
        printer = write("printer.json", cli_printer(printer_profile))
    if request.process:
        process_profile = prepare_profile(request.process, "process", engine.profiles, index, printer_profile)
        process = write("preset.json", process_profile)
    profiles = [prepare_profile(raw, "filament", engine.profiles, index, printer_profile) for raw in request.filaments]
    paths = [write(f"filament_{i}.json", profile) for i, profile in enumerate(profiles, 1)]
    colours = (
        apply_quirks(request.model, profiles, process_loaded=bool(printer and process)) if engine.is_bambu else None
    )
    if not request.options.get("arrange") and placed_in_editor(request.model):
        request.options["arrange"] = "0"
    named = request.options.get("bedType") or (process_profile or {}).get("curr_bed_type")
    if printer_profile and not named and not project_names_a_bed(request.model):
        request.options["bedType"] = default_bed_type(printer_profile, index) or ""
    args = build_args(request, printer=printer, process=process, filaments=paths, colours=colours, output=output)
    return [str(engine.program), *args], output


def _collect(request: SliceRequest, output: Path, code: int, log_path: Path) -> SliceOutput:
    suffix = ".3mf" if request.export_3mf else ".gcode"
    files = sorted(p for p in output.iterdir() if p.suffix.lower() == suffix)
    if code != 0 or not files:
        raise _failure(code, output, log_path)
    # Several files only happen for G-code of all plates at once (plate 0).
    if len(files) > 1:
        bundle = output / "result.zip"
        with zipfile.ZipFile(bundle, "w", zipfile.ZIP_DEFLATED) as archive:
            for path in files:
                archive.write(path, path.name)
        totals = read_totals(bundle)
        return SliceOutput(bundle.read_bytes(), bundle.name, *totals)
    return SliceOutput(files[0].read_bytes(), files[0].name, *read_totals(files[0]))


class Slicer:
    """Runs slices one at a time: two at once can take all of a small PC's memory."""

    def __init__(self) -> None:
        self.progress = ProgressStore()
        self._turn = asyncio.Semaphore(1)

    async def _wait_turn(self, request_id: str | None) -> None:
        while True:
            self.progress.touch(request_id)
            try:
                await asyncio.wait_for(self._turn.acquire(), timeout=2.0)
                return
            except TimeoutError:
                continue

    async def slice(self, engine: Engine, request: SliceRequest, work: Path) -> SliceOutput:
        """Slice ``request``, whose model is in ``work``/input."""
        if len(request.filaments) > MAX_FILAMENTS:
            raise EngineError(400, f"At most {MAX_FILAMENTS} filament profiles")
        request_id = request.options.get("requestId")
        await self._wait_turn(request_id)
        try:
            command, output = await asyncio.to_thread(_prepare, engine, request, work)
            log_path = work / "slicer.log"
            started = time.monotonic()
            code = await _run(command, log_path, self.progress, request_id)
            logger.info(
                "Local slicer: %s finished with code %s in %.0fs",
                request.filename,
                code,
                time.monotonic() - started,
            )
            return await asyncio.to_thread(_collect, request, output, code, log_path)
        except OSError as exc:
            raise EngineError(500, "Could not run the installed slicer", str(exc)) from exc
        finally:
            self._turn.release()
            self.progress.finish(request_id)


def make_workdir() -> Path:
    work = Path(tempfile.mkdtemp(prefix="bambuddy-slice-"))
    (work / "input").mkdir()
    return work


def remove_workdir(work: Path) -> None:
    shutil.rmtree(work, ignore_errors=True)
