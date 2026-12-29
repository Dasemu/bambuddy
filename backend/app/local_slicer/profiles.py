"""Presets of the installed slicer: listing them, and flattening one.

The slicer's command line does not follow a preset's ``inherits`` chain, so
every preset is flattened against the presets the slicer ships. The rules here
follow the sidecar Bambuddy documents (github.com/maziggy/orca-slicer-api,
AGPL-3.0), so both slice alike; the issue numbers are Bambuddy's.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from backend.app.local_slicer.errors import EngineError
from backend.app.schemas.slicer import BED_TYPES, canonical_bed_type

logger = logging.getLogger(__name__)

CATEGORIES = ("machine", "process", "filament")
FILAMENT_LIBRARY = "OrcaFilamentLibrary"
MAX_DEPTH = 16

_TEMPLATE_MARKER = " template "
_TEMPLATE_IDENTITY_KEYS = {"name", "inherits", "instantiation", "type", "from"}
_VARIANT_KEYS = ("filament_max_volumetric_speed", "nozzle_temperature", "nozzle_temperature_initial_layer")
_VENDOR_RANK = {"Bambu Lab": 0, "Generic": 1}


@dataclass
class _Tree:
    files: dict[str, dict[str, Path]] = field(default_factory=lambda: {c: {} for c in CATEGORIES})


@dataclass
class ProfileIndex:
    """Where each shipped preset is: Bambu's own, then OrcaSlicer's library."""

    vendor: _Tree
    library: _Tree | None

    def lookup(self, category: str, name: str, scope: str = "vendor") -> tuple[Path, str] | None:
        if scope == "vendor" and name in self.vendor.files[category]:
            return self.vendor.files[category][name], "vendor"
        if self.library and name in self.library.files[category]:
            return self.library.files[category][name], "library"
        return None


def _read_json(path: Path) -> dict | None:
    try:
        data = json.loads(path.read_text("utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _read_tree(root: Path) -> _Tree:
    tree = _Tree()
    manifest = _read_json(root.parent / f"{root.name}.json") or {}
    base = root.resolve()
    for category in CATEGORIES:
        files = tree.files[category]
        entries = manifest.get(f"{category}_list")
        for entry in entries if isinstance(entries, list) else []:
            name = entry.get("name") if isinstance(entry, dict) else None
            sub_path = entry.get("sub_path") if isinstance(entry, dict) else None
            if not (isinstance(name, str) and name and isinstance(sub_path, str) and sub_path):
                continue
            path = (base / sub_path).resolve()
            if path.is_relative_to(base):
                files.setdefault(name, path)
        # Presets the manifest does not name, by file name.
        for path in sorted((root / category).glob("*.json")):
            files.setdefault(path.stem, path)
    return tree


def load_index(root: Path) -> ProfileIndex:
    library_root = root.parent / FILAMENT_LIBRARY
    library = _read_tree(library_root) if library_root.is_dir() else None
    if library:
        library.files["machine"].clear()
        library.files["process"].clear()
    return ProfileIndex(_read_tree(root), library)


# --- Flattening one preset ---------------------------------------------------


def _strip_sentinels(profile: dict) -> None:
    """Drop "-1" and "": the program's "use the default", refused by its command line."""
    for key in list(profile):
        value = profile[key]
        if value in ("-1", "") or (isinstance(value, list) and value and all(v in ("-1", "") for v in value)):
            del profile[key]


def _normalize_from(profile: dict) -> None:
    if not profile.get("inherits") and profile.get("from") in ("User", "System"):
        profile["from"] = "system"


def default_bed_type(printer: dict, index: ProfileIndex) -> str | None:
    """The plate the slicer's own window picks for this printer. Its command
    line always starts from the Cool Plate, too cold for the others."""
    model = printer.get("printer_model")
    found = index.lookup("machine", model) if isinstance(model, str) else None
    bed = (_read_json(found[0]) or {}).get("default_bed_type") if found else None
    bed = canonical_bed_type(bed) if isinstance(bed, str) else None
    return bed if bed in BED_TYPES else None


def _companions(root: Path, category: str) -> dict[str, list[Path]]:
    """Files "<preset> template <key>.json": settings kept beside a preset.

    They hold the real start G-code of each printer. Without it a print heats
    up and extrudes nothing (#2838).
    """
    found: dict[str, list[Path]] = {}
    for path in sorted((root / category).glob(f"*{_TEMPLATE_MARKER}*.json")):
        owner = path.stem.rpartition(_TEMPLATE_MARKER)[0]
        if owner:
            found.setdefault(owner, []).append(path)
    return found


def resolve_profile(
    profile: dict, category: str, root: Path, *, index: ProfileIndex | None = None, keep_system_parent: bool = False
) -> dict:
    """Flatten ``profile``'s ``inherits`` chain into one preset."""
    index = index or load_index(root)
    companions = _companions(root, category)
    current = dict(profile)
    _strip_sentinels(current)
    scope = "vendor"
    system_parent: str | None = None
    own_name = profile.get("name")
    is_bundled = isinstance(own_name, str) and index.lookup(category, own_name.removeprefix("# ")) is not None

    depth = 0
    while isinstance(current.get("inherits"), str) and current["inherits"]:
        if depth >= MAX_DEPTH:
            raise EngineError(500, "Profile inheritance chain exceeded maximum depth", f"{category}: {own_name}")
        parent_name = current["inherits"]
        found = index.lookup(category, parent_name, scope)
        if not found:
            del current["inherits"]
            break
        path, scope = found
        parent = _read_json(path)
        if parent is None:
            raise EngineError(500, f'Bundled profile is not readable: "{parent_name}"', str(path))
        if scope == "vendor":
            for companion_path in companions.get(parent_name, []):
                companion = _read_json(companion_path)
                if companion is None:
                    raise EngineError(500, "Bundled profile template is not readable", str(companion_path))
                for key, value in companion.items():
                    if key not in _TEMPLATE_IDENTITY_KEYS:
                        parent.setdefault(key, value)
            if system_parent is None and parent.get("instantiation") == "true":
                system_parent = parent_name
        merged = {**parent, **current}
        if parent.get("inherits"):
            merged["inherits"] = parent["inherits"]
        else:
            merged.pop("inherits", None)
        current = merged
        depth += 1

    _normalize_from(current)
    if isinstance(current.get("name"), str):
        current["name"] = current["name"].removeprefix("# ")
    if keep_system_parent and not is_bundled and system_parent and current.get("name") != system_parent:
        # The user's own printer preset: remember the system one it came from,
        # the only name the compatibility check knows (#3250).
        current["inherits"] = system_parent
        current["from"] = "User"
    return current


def printer_identity(printer: dict | None) -> tuple[str, str] | None:
    """(own name, system name) of a user's printer preset, else None."""
    if not printer or printer.get("from") != "User":
        return None
    name, parent = printer.get("name"), printer.get("inherits")
    if isinstance(name, str) and isinstance(parent, str) and parent and parent != name:
        return name, parent
    return None


def cli_printer(printer: dict) -> dict:
    """The printer preset as the command line gets it: named as its system preset."""
    identity = printer_identity(printer)
    if not identity:
        return printer
    preset = {**printer, "name": identity[1], "from": "system"}
    del preset["inherits"]
    return preset


def _accept_printer_parent(profile: dict, identity: tuple[str, str] | None) -> None:
    printers = profile.get("compatible_printers")
    if identity and isinstance(printers, list) and identity[0] in printers and identity[1] not in printers:
        profile["compatible_printers"] = [*printers, identity[1]]


def _name_filament_variants(filament: dict, printer: dict | None) -> None:
    """Name the nozzle variants a filament has values for (#3136)."""
    lists = (printer or {}).get("extruder_variant_list")
    if not isinstance(lists, list) or not lists or not all(isinstance(item, str) for item in lists):
        return
    variants = list(dict.fromkeys(v.strip() for item in lists for v in item.split(",") if v.strip()))
    named = filament.get("filament_extruder_variant")
    named = named if isinstance(named, list) else ["Direct Drive Standard"]
    if len(variants) <= len(named) or named != variants[: len(named)]:
        return
    if any(isinstance(filament.get(k), list) and len(filament[k]) == len(variants) for k in _VARIANT_KEYS):
        filament["filament_extruder_variant"] = variants
        filament["filament_self_index"] = ["1"] * len(variants)


def prepare_profile(raw: bytes, category: str, root: Path, index: ProfileIndex, printer: dict | None = None) -> dict:
    """Parse an uploaded preset and make it one the command line accepts."""
    try:
        profile = json.loads(raw)
    except ValueError as exc:
        raise EngineError(400, f"Invalid JSON in uploaded {category} profile", str(exc)) from exc
    if not isinstance(profile, dict):
        raise EngineError(400, f"Invalid {category} profile", "Expected a JSON object")
    if profile.get("inherits"):
        profile = resolve_profile(profile, category, root, index=index, keep_system_parent=category == "machine")
    if not profile.get("type"):
        profile["type"] = category
    _normalize_from(profile)
    if category != "machine":
        _accept_printer_parent(profile, printer_identity(printer))
    if category == "filament":
        _name_filament_variants(profile, printer)
    return profile


# --- Listing the shipped presets ---------------------------------------------

_Parent = Callable[[str, str], tuple[dict, str] | None]


def _read_presets(files: dict[str, Path]) -> dict[str, dict]:
    presets: dict[str, dict] = {}
    for path in files.values():
        data = _read_json(path)
        if not data:
            continue
        name = data.get("name")
        if isinstance(name, str) and name:
            presets.setdefault(name, data)
    return presets


def _inherited(profile: dict, scope: str, key: str, parent_of: _Parent):
    seen: set[tuple[str, str]] = set()
    current: dict | None = profile
    while current is not None:
        if key in current:
            return current[key]
        parent = current.get("inherits")
        if not isinstance(parent, str) or not parent or (scope, parent) in seen:
            return None
        seen.add((scope, parent))
        found = parent_of(parent, scope)
        current, scope = found if found else (None, scope)
    return None


def _names(value) -> list[str] | None:
    raw = [value] if isinstance(value, str) else value
    if not isinstance(raw, list):
        return None
    return [v.strip() for v in raw if isinstance(v, str) and v.strip()] or None


def _first(value) -> str | None:
    value = value[0] if isinstance(value, list) and value else value
    return value if isinstance(value, str) and value else None


def _list_presets(presets: dict[str, dict], kind: str, parent_of: _Parent, scope: str = "vendor") -> list[dict]:
    out = []
    for preset in presets.values():
        if preset.get("instantiation") and preset["instantiation"] != "true":
            continue
        # A printer model ("Bambu Lab P1S", no nozzle) is no preset: nothing can
        # be sliced with it.
        if preset.get("type") == "machine_model":
            continue
        entry: dict = {"name": preset["name"], "base_id": preset.get("inherits")}
        if kind != "printer":
            entry["compatible_printers"] = _names(_inherited(preset, scope, "compatible_printers", parent_of))
        if kind == "filament":
            support = _first(_inherited(preset, scope, "filament_is_support", parent_of))
            entry["filament_type"] = _first(_inherited(preset, scope, "filament_type", parent_of))
            entry["filament_colour"] = _first(_inherited(preset, scope, "filament_colour", parent_of))
            entry["filament_is_support"] = {"1": True, "0": False}.get(support or "")
            entry["filament_vendor"] = _first(_inherited(preset, scope, "filament_vendor", parent_of))
        out.append(entry)
    return sorted(out, key=lambda e: e["name"].casefold())


def _preferred_first(entry: dict) -> tuple:
    # Bambuddy takes the first preset of a material when several fit, so real
    # filaments go before supports, and Bambu's own before Generic and others.
    return (
        entry["filament_is_support"] is True,
        _VENDOR_RANK.get(entry["filament_vendor"] or "", 2),
        entry["name"].casefold(),
    )


def _alias(preset: dict) -> str:
    alias = preset.get("alias")
    if isinstance(alias, str) and alias:
        return alias
    return preset["name"].partition("@")[0].rstrip() or preset["name"]


def _list_library(library: dict[str, dict], vendor: dict[str, dict], machines: dict[str, dict], parent_of: _Parent):
    """OrcaSlicer's shared filaments, each with the printers it is offered on:
    all of them, minus those with a preset of the same material of their own."""
    if not library:
        return []
    superseded: dict[str, set[str]] = {}
    for scope, presets in (("vendor", vendor), ("library", library)):
        for preset in presets.values():
            printers = _names(_inherited(preset, scope, "compatible_printers", parent_of))
            if printers:
                superseded.setdefault(_alias(preset), set()).update(printers)
    printers = sorted(
        name for name, m in machines.items() if m.get("instantiation") == "true" and m.get("type") != "machine_model"
    )
    out = []
    for entry in _list_presets(library, "filament", parent_of, "library"):
        if entry["compatible_printers"] is None:
            excluded = superseded.get(_alias(library[entry["name"]]), set())
            entry["compatible_printers"] = [name for name in printers if name not in excluded]
            if not entry["compatible_printers"]:
                continue
        out.append(entry)
    return out


def list_bundled(root: Path) -> dict[str, list[dict]]:
    """The presets the slicer ships, in the shape of the sidecar's /profiles/bundled."""
    index = load_index(root)
    machines, processes, filaments = (_read_presets(index.vendor.files[c]) for c in CATEGORIES)
    library = _read_presets(index.library.files["filament"]) if index.library else {}

    def only(presets: dict[str, dict]) -> _Parent:
        return lambda name, scope: (presets[name], scope) if name in presets else None

    def filament_parent(name: str, scope: str) -> tuple[dict, str] | None:
        if scope == "vendor" and name in filaments:
            return filaments[name], "vendor"
        return (library[name], "library") if name in library else None

    own = sorted(_list_presets(filaments, "filament", filament_parent), key=_preferred_first)
    shared = sorted(_list_library(library, filaments, machines, filament_parent), key=_preferred_first)
    return {
        "printer": _list_presets(machines, "printer", only(machines)),
        "process": _list_presets(processes, "process", only(processes)),
        "filament": [*own, *shared],
    }


def cached_bundled(root: Path, key: str, cache: Path) -> dict[str, list[dict]]:
    """``list_bundled``, kept in ``cache`` until ``key`` (the slicer's version) changes.

    Reading some thousands of files took 23 s on the shop's PC, too long to
    wait for after every restart.
    """
    stored = _read_json(cache)
    if stored and stored.get("key") == key and isinstance(stored.get("presets"), dict):
        return stored["presets"]
    presets = list_bundled(root)
    try:
        cache.parent.mkdir(parents=True, exist_ok=True)
        tmp = cache.with_suffix(".tmp")
        tmp.write_text(json.dumps({"key": key, "presets": presets}), "utf-8")
        tmp.replace(cache)
    except OSError as exc:
        logger.warning("Local slicer: could not save the preset list: %s", exc)
    return presets
