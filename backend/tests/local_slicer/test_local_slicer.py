"""The in-process slicing engine, driven through upstream's own client with a
stand-in for the slicer program."""

import asyncio
import io
import json
import os
import sys
import zipfile
from pathlib import Path

import httpx
import pytest

from backend.app.local_slicer import client as client_module, install, local_engine_client, local_engine_url
from backend.app.local_slicer.engine import BAMBU, ORCA, find_engine
from backend.app.local_slicer.errors import EngineError
from backend.app.local_slicer.profiles import list_bundled, load_index, prepare_profile, resolve_profile
from backend.app.local_slicer.quirks import apply_quirks
from backend.app.local_slicer.slicing import SliceRequest, build_args, read_totals, safe_model_name
from backend.app.services.slicer_api import (
    SlicerApiServerError,
    SlicerApiService,
    SlicerInputError,
    SlicerTimeoutError,
)

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="the stand-in program is a POSIX script")

GCODE = (
    "; HEADER_BLOCK_START\n; model printing time: 1m 2s; total estimated time: 1h 2m 3s\n"
    "; total filament length [mm] : 100.50,20.25\n; total filament weight [g] : 1.50,0.25\nG1 X1\n"
)

FAKE_SLICER = """#!{python}
import json, os, sys, time, zipfile
from pathlib import Path
args = sys.argv[1:]
out = Path(args[args.index("--outputdir") + 1])
here = Path(__file__).parent
(here / "args.json").write_text(json.dumps(args))
mode = os.environ.get("FAKE_SLICER_MODE", "ok")
if mode == "hang":
    (here / "pid").write_text(str(os.getpid()))
    time.sleep(60)
if mode == "fail":
    print("printable area exceeded")
    (out / "result.json").write_text(json.dumps({{"error_string": "Some objects are off the plate"}}))
    sys.exit(206)
if "--load-settings" in args:
    for i, path in enumerate(args[args.index("--load-settings") + 1].split(";")):
        (here / f"loaded_{{i}}.json").write_text(Path(path).read_text("utf-8"), "utf-8")
if mode == "nothing":
    sys.exit(0)
with zipfile.ZipFile(out / "result.3mf", "w") as z:
    z.writestr("Metadata/plate_1.gcode", {gcode!r})
"""


def _write(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), "utf-8")


@pytest.fixture
def slicer(tmp_path, monkeypatch):
    """A slicer install: a program and a small tree of presets."""
    root = tmp_path / "slicer"
    bbl = root / "resources" / "profiles" / "BBL"
    _write(
        bbl.parent / "BBL.json",
        {
            "version": "02.09.00.89",
            "filament_list": [{"name": "Poly PLA @BBL P1S", "sub_path": "filament/Poly/poly.json"}],
        },
    )
    _write(bbl / "machine" / "common.json", {"name": "common", "instantiation": "false", "machine_start_gcode": "stub"})
    _write(
        bbl / "machine" / "P1S 0.4.json",
        {"name": "P1S 0.4", "inherits": "common", "instantiation": "true", "from": "system", "bed": "256"}
        | {"printer_model": "P1S"},
    )
    _write(
        bbl / "machine" / "P1S.json",
        {"name": "P1S", "type": "machine_model", "default_bed_type": "Textured PEI Plate"},
    )
    _write(
        bbl / "machine" / "P1S 0.4 template machine_start_gcode.json",
        {"name": "x", "instantiation": "false", "machine_start_gcode": "real start"},
    )
    _write(
        bbl / "process" / "0.20 Standard.json",
        {"name": "0.20 Standard", "instantiation": "true", "compatible_printers": ["P1S 0.4"], "layer": "0.2"},
    )
    _write(
        bbl / "filament" / "Generic PLA.json",
        {"name": "Generic PLA", "instantiation": "true", "filament_type": ["PLA"], "filament_vendor": ["Generic"]},
    )
    _write(
        bbl / "filament" / "Bambu PLA.json",
        {"name": "Bambu PLA", "instantiation": "true", "inherits": "Generic PLA", "filament_vendor": ["Bambu Lab"]},
    )
    _write(bbl / "filament" / "Poly" / "poly.json", {"name": "Poly PLA @BBL P1S", "inherits": "Generic PLA"})
    program = root / "bambu-studio"
    program.write_text(FAKE_SLICER.format(python=sys.executable, gcode=GCODE), "utf-8")
    program.chmod(0o755)
    monkeypatch.setenv("LOCAL_BAMBU_STUDIO_PATH", str(program))
    monkeypatch.setenv("LOCAL_ORCASLICER_PATH", str(tmp_path / "missing"))
    monkeypatch.setattr("backend.app.local_slicer.app.app_settings.base_dir", tmp_path / "data")
    monkeypatch.setattr(client_module, "_client", None)
    return root


def _call(**overrides):
    params = {
        "model_bytes": b"solid x\nendsolid x\n",
        "model_filename": "Gato: ñ.stl",
        "printer_profile_json": json.dumps({"inherits": "P1S 0.4", "name": "Mi P1S"}),
        "process_profile_json": json.dumps({"inherits": "0.20 Standard", "name": "0.20 Standard"}),
        "filament_profile_jsons": [json.dumps({"inherits": "Bambu PLA", "name": "Bambu PLA"})],
        "export_3mf": True,
        **overrides,
    }
    return params


async def test_slices_through_upstreams_client(slicer):
    async with SlicerApiService(local_engine_url(BAMBU)) as service:
        result = await service.slice_with_profiles(**_call(arrange=True, plate=2, request_id="abc"))
    assert zipfile.is_zipfile(io.BytesIO(result.content))
    assert result[1:] == (3723, 1.75, 120.75)

    args = json.loads((slicer / "args.json").read_text())
    assert args[args.index("--slice") + 1] == "2"
    assert args[args.index("--arrange") + 1] == "1"
    assert "--orient" not in args
    assert args[-1].endswith("/input/Gato_ ñ.stl")
    # The work folder is gone, model and all.
    assert not Path(args[-1]).parent.parent.exists()

    # The user's own printer preset goes flattened, under its system name.
    printer = json.loads((slicer / "loaded_0.json").read_text("utf-8"))
    assert printer["name"] == "P1S 0.4"
    assert printer["from"] == "system"
    assert printer["machine_start_gcode"] == "real start"
    assert "inherits" not in printer


async def test_a_plate_from_the_editor_is_not_rearranged(slicer):
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as z:
        z.writestr("3D/3dmodel.model", '<model><metadata name="Application">Bambuddy Editor</metadata></model>')
    plate = {"model_bytes": data.getvalue(), "model_filename": "plate.3mf"}
    async with SlicerApiService(local_engine_url(BAMBU)) as service:
        await service.slice_with_profiles(**_call(**plate))
        args = json.loads((slicer / "args.json").read_text())
        assert args[args.index("--arrange") + 1] == "0"
        # Asking for it in the Slice dialog still arranges.
        await service.slice_with_profiles(**_call(**plate, arrange=True))
        args = json.loads((slicer / "args.json").read_text())
        assert args[args.index("--arrange") + 1] == "1"


async def test_the_plate_is_the_printers_own_unless_named(slicer):
    async def bed(**overrides):
        async with SlicerApiService(local_engine_url(BAMBU)) as service:
            await service.slice_with_profiles(**_call(**overrides))
        args = json.loads((slicer / "args.json").read_text())
        return args[args.index("--curr-bed-type") + 1] if "--curr-bed-type" in args else None

    assert await bed() == "Textured PEI Plate"
    # The Slice dialog's plate comes in the process preset.
    process = {"inherits": "0.20 Standard", "name": "Mine", "curr_bed_type": "Cool Plate"}
    assert await bed(process_profile_json=json.dumps(process)) is None
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as z:
        z.writestr("Metadata/project_settings.config", '{"curr_bed_type": "High Temp Plate"}')
    assert await bed(model_bytes=data.getvalue(), model_filename="project.3mf") is None


async def test_slicer_error_reaches_the_user(slicer, monkeypatch):
    monkeypatch.setenv("FAKE_SLICER_MODE", "fail")
    async with SlicerApiService(local_engine_url(BAMBU)) as service:
        with pytest.raises(SlicerApiServerError, match="Some objects are off the plate"):
            await service.slice_with_profiles(**_call())


async def test_success_without_a_file_is_an_error(slicer, monkeypatch):
    monkeypatch.setenv("FAKE_SLICER_MODE", "nothing")
    async with SlicerApiService(local_engine_url(BAMBU)) as service:
        with pytest.raises(SlicerApiServerError, match="Failed to slice the model"):
            await service.slice_with_profiles(**_call())


async def test_bad_profile_is_an_input_error(slicer):
    async with SlicerApiService(local_engine_url(BAMBU)) as service:
        with pytest.raises(SlicerInputError):
            await service.slice_with_profiles(**_call(printer_profile_json="{not json"))


async def test_hung_slicer_is_stopped_and_frees_the_turn(slicer, monkeypatch):
    monkeypatch.setenv("FAKE_SLICER_MODE", "hang")
    async with SlicerApiService(local_engine_url(BAMBU), timeout_seconds=2) as service:
        service.progress_poll_interval = 0.2
        # Upstream gives up once the progress stops moving, and cancels the request.
        with pytest.raises(SlicerTimeoutError, match="stopped reporting progress"):
            await service.slice_with_profiles(**_call(request_id="slow"))
        with pytest.raises(ProcessLookupError):
            os.kill(int((slicer / "pid").read_text()), 0)
        # Later slices are not left waiting for the stopped one.
        monkeypatch.setenv("FAKE_SLICER_MODE", "ok")
        await asyncio.wait_for(service.slice_with_profiles(**_call()), timeout=20)


async def test_bundled_presets_are_listed_and_cached(slicer, tmp_path):
    async with SlicerApiService(local_engine_url(BAMBU)) as service:
        listed = await service.list_bundled_profiles()
    assert [p["name"] for p in listed["printer"]] == ["P1S 0.4"]
    assert listed["process"][0]["compatible_printers"] == ["P1S 0.4"]
    # Bambu's own first, and the preset in a subfolder is found.
    assert [f["name"] for f in listed["filament"]] == ["Bambu PLA", "Generic PLA", "Poly PLA @BBL P1S"]
    assert listed["filament"][0]["filament_type"] == "PLA"
    assert (tmp_path / "data" / "local-slicer" / "presets-bambu_studio.json").exists()


async def test_resolve_and_health(slicer):
    async with SlicerApiService(local_engine_url(BAMBU)) as service:
        resolved = await service.resolve_profile(json.dumps({"inherits": "0.20 Standard", "wall": "-1"}), "process")
        health = await service._client.get(f"{service.base_url}/health")
    assert resolved.reason == "ok"
    assert resolved.values["layer"] == "0.2"
    assert "wall" not in resolved.values
    assert health.json()["checks"]["slicer"]["version"] == "02.09.00.89"


def test_engine_is_found_only_when_installed(slicer, monkeypatch):
    assert find_engine(BAMBU).program == slicer / "bambu-studio"
    assert find_engine(ORCA) is None
    monkeypatch.setenv("LOCAL_SLICER_ENABLED", "false")
    assert find_engine(BAMBU) is None


def test_only_the_engines_address_is_answered_in_process():
    assert isinstance(local_engine_client(local_engine_url(BAMBU) + "/"), httpx.AsyncClient)
    assert local_engine_client("http://localhost:3001") is None
    assert local_engine_client("http://local-slicer.invalid/other") is None


def test_startup_uses_the_engine_unless_an_address_was_set(slicer, monkeypatch):
    class Config:
        bambu_studio_api_url = "http://localhost:3001"
        slicer_api_url = "http://localhost:3003"
        model_fields_set: set[str] = set()

    config = Config()
    monkeypatch.setattr(install, "app_settings", config)
    assert install._use_engine(BAMBU) is True
    assert config.bambu_studio_api_url == local_engine_url(BAMBU)
    assert install._use_engine(ORCA) is False
    config.model_fields_set = {"bambu_studio_api_url"}
    config.bambu_studio_api_url = "http://nas:3001"
    assert install._use_engine(BAMBU) is False
    assert config.bambu_studio_api_url == "http://nas:3001"


def test_inheritance_loop_is_an_error(tmp_path):
    root = tmp_path / "BBL"
    _write(root / "process" / "a.json", {"name": "a", "inherits": "b"})
    _write(root / "process" / "b.json", {"name": "b", "inherits": "a"})
    with pytest.raises(EngineError, match="maximum depth"):
        resolve_profile({"inherits": "a"}, "process", root)
    assert len(list_bundled(root)["process"]) == 2


def test_filament_names_its_nozzle_variants(tmp_path):
    index = load_index(tmp_path / "BBL")
    printer = {"extruder_variant_list": ["Direct Drive Standard,Direct Drive High Flow"]}
    raw = json.dumps({"name": "PLA", "filament_max_volumetric_speed": ["21", "40"]}).encode()
    filament = prepare_profile(raw, "filament", tmp_path / "BBL", index, printer)
    assert filament["filament_extruder_variant"] == ["Direct Drive Standard", "Direct Drive High Flow"]


def _project(path: Path, application: str) -> Path:
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("3D/3dmodel.model", f'<model><metadata name="Application">{application}</metadata>ñ</model>')
        z.writestr("Metadata/other.bin", b"\x00\x01")
    return path


def test_old_project_is_marked_as_2_0(tmp_path):
    path = _project(tmp_path / "p.3mf", "BambuStudio-01.10.01.50")
    same = [{"name": "PLA", "filament_colour": ["#FF0000"]}, {"name": "PLA", "filament_colour": ["#00FF00"]}]
    assert apply_quirks(path, same, process_loaded=True) == ["#FF0000", "#00FF00"]
    with zipfile.ZipFile(path) as z:
        assert z.read("3D/3dmodel.model").decode() == (
            '<model><metadata name="Application">BambuStudio-02.00.00.00</metadata>ñ</model>'
        )
        assert z.read("Metadata/other.bin") == b"\x00\x01"


def test_colours_are_left_out_when_they_would_do_harm(tmp_path):
    same = [{"name": "PLA", "filament_colour": ["#FF0000"]}, {"name": "PLA", "filament_colour": ["#00FF00"]}]
    older = _project(tmp_path / "old.3mf", "BambuStudio-01.04.02.10")
    assert apply_quirks(older, same, process_loaded=True) is None
    new = _project(tmp_path / "new.3mf", "BambuStudio-02.09.02.62")
    assert apply_quirks(new, [same[0], {**same[1], "name": "PETG"}], process_loaded=True) is None
    assert apply_quirks(tmp_path / "x.stl", same, process_loaded=True) is None


def _args(options: dict, filaments: list[str]) -> list[str]:
    request = SliceRequest(model=Path("m.3mf"), filename="m.3mf", options={"exportType": "3mf", **options})
    return build_args(request, printer="p", process="q", filaments=filaments, colours=None, output=Path("out"))


def test_remap_arguments():
    remap = {
        "oldToNew": [1, 2],
        "colours": ["#FF0000", "#00FF00"],
        "isMixed": [False, True],
        "components": ["", "1,1"],
        "ratios": ["", "1,1"],
        "gradient": [False, False],
        "gradientRange": ["", ""],
        "gradientCurve": ["", ""],
    }
    args = _args({"noSlice": "true", "filamentRemap": json.dumps(remap)}, ["a"])
    assert "--slice" not in args
    assert args[args.index("--load-filaments") + 1] == "a;"
    assert "--filament-is-mixed=0,1" in args
    assert args[args.index("--old-to-new-filament-map") + 1] == "1,2"
    with pytest.raises(EngineError, match="Invalid filamentRemap"):
        _args({"filamentRemap": json.dumps({**remap, "oldToNew": [3]})}, ["a"])


@pytest.mark.parametrize("bad", [{"plate": "1 --x"}, {"filamentMap": "0"}, {"nozzleVolumeType": "Turbo"}])
def test_bad_options_are_refused(bad):
    with pytest.raises(EngineError):
        _args(bad, ["a"])


def test_totals_are_read_from_both_ends_of_a_large_gcode(tmp_path):
    path = tmp_path / "plate.gcode"
    path.write_text("G1 X1\n" * 400_000 + "; filament used [g] = 2.5\n; filament used [mm] = 800\n", "utf-8")
    assert read_totals(path) == (0, 2.5, 800.0)


def test_model_names_are_valid_on_windows():
    assert safe_model_name('a<b>:"c".stl') == "a_b___c_.stl"
    assert safe_model_name("../../a/b.stl") == "_.._a_b.stl"
    assert safe_model_name("...") == "model"
