"""Scenarios for the Windows updater script (backend/app/business/windows/update.ps1).

The script runs under PowerShell with services, the installer, GitHub and ACLs
replaced by fakes (windows_harness.ps1). Skipped where pwsh is not installed.
"""

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
UPDATE_SCRIPT = REPO / "backend" / "app" / "business" / "windows" / "update.ps1"
HARNESS = Path(__file__).with_name("windows_harness.ps1")
PWSH = shutil.which("pwsh") or os.environ.get("PWSH")

pytestmark = pytest.mark.skipif(not PWSH, reason="PowerShell (pwsh) is not installed")


class Install:
    def __init__(self, root: Path, installed_tag: str | None = "fork-1.4.0-1"):
        self.root = root
        for name in ("deploy", "data", "app/backend/app/business"):
            (root / name).mkdir(parents=True, exist_ok=True)
        (root / "data" / "bambuddy.db").write_text("db-before")
        if installed_tag:
            self.build_info.write_text(json.dumps({"tag": installed_tag}))

    @property
    def build_info(self) -> Path:
        return self.root / "app" / "backend" / "app" / "business" / "build_info.json"

    def run(self, ref: str = "main", **options: str) -> dict:
        (self.root / "deploy" / "request.json").write_text(json.dumps({"ref": ref, "requested_by": "admin"}))
        args = [PWSH, "-NoProfile", "-File", str(HARNESS), "-UpdateScript", str(UPDATE_SCRIPT), "-Root", str(self.root)]
        for key, value in options.items():
            args += [f"-{key}", value]
        result = subprocess.run(args, capture_output=True, text=True, timeout=120, check=False)
        assert result.returncode == 0, result.stdout + result.stderr
        return json.loads((self.root / "deploy" / "status.json").read_text())

    @property
    def calls(self) -> list[str]:
        return (self.root / "calls.txt").read_text().splitlines()

    @property
    def tag(self) -> str | None:
        return json.loads(self.build_info.read_text())["tag"] if self.build_info.exists() else None

    @property
    def database(self) -> str:
        return (self.root / "data" / "bambuddy.db").read_text()

    def backups(self) -> list[Path]:
        return sorted((self.root / "state" / "backups").glob("pre-update-*"))


def test_installs_latest_release_after_backup(tmp_path):
    install = Install(tmp_path)
    status = install.run()

    assert status["state"] == "success"
    assert status["commit"] == "fork-1.4.0-2"
    assert status["finished_at"]
    assert install.tag == "fork-1.4.0-2"
    assert not (tmp_path / "deploy" / "request.json").exists()
    # The rollback installer is fetched before the service is touched.
    assert install.calls.index("download:fork-1.4.0-1/exe") < install.calls.index("stop")
    assert install.calls.index("stop") < install.calls.index("install:fork-1.4.0-2")
    [backup] = install.backups()
    assert (backup / "bambuddy.db").read_text() == "db-before"
    assert (tmp_path / "state" / "installers" / "installed.tag").read_text() == "fork-1.4.0-2"
    assert "Health check passed" in (tmp_path / "deploy" / "last.log").read_text()


def test_second_update_reuses_saved_installer_for_rollback(tmp_path):
    install = Install(tmp_path)
    install.run()
    status = install.run(Releases="fork-1.4.0-1,fork-1.4.0-2,fork-1.4.0-3", Latest="fork-1.4.0-3")

    assert status["state"] == "success"
    assert install.tag == "fork-1.4.0-3"
    assert "release:fork-1.4.0-2" not in install.calls


def test_already_on_latest_changes_nothing(tmp_path):
    install = Install(tmp_path, installed_tag="fork-1.4.0-2")
    status = install.run()

    assert status["state"] == "success"
    assert status["message"] == "Already on fork-1.4.0-2"
    assert "stop" not in install.calls
    assert install.database == "db-before"


def test_named_release_is_installed(tmp_path):
    install = Install(tmp_path, installed_tag="fork-1.4.0-2")
    status = install.run(ref="fork-1.4.0-1")

    assert status["state"] == "success"
    assert install.tag == "fork-1.4.0-1"


def test_checksum_mismatch_stops_before_any_change(tmp_path):
    install = Install(tmp_path)
    status = install.run(TamperTag="fork-1.4.0-2")

    assert status["state"] == "failed"
    assert "Checksum mismatch" in status["message"]
    assert "before anything changed" in status["message"]
    assert "stop" not in install.calls
    assert install.tag == "fork-1.4.0-1"
    assert install.database == "db-before"


def test_unknown_release_fails_without_change(tmp_path):
    install = Install(tmp_path)
    status = install.run(ref="fork-9.9.9-1")

    assert status["state"] == "failed"
    assert "404" in status["message"]
    assert "stop" not in install.calls


def test_unknown_installed_version_refuses(tmp_path):
    install = Install(tmp_path, installed_tag=None)
    status = install.run()

    assert status["state"] == "failed"
    assert "installed version is unknown" in status["message"]
    assert "stop" not in install.calls
    assert install.database == "db-before"


def test_crashing_version_rolls_back_and_restores_database(tmp_path):
    install = Install(tmp_path)
    status = install.run(CrashTag="fork-1.4.0-2")

    assert status["state"] == "failed"
    assert "Rolled back to fork-1.4.0-1" in status["message"]
    assert status["commit"] == "fork-1.4.0-1"
    assert install.tag == "fork-1.4.0-1"
    # The new version's migrated database is replaced by the copy.
    assert install.database == "db-before"
    calls = install.calls
    assert calls.index("install:fork-1.4.0-2") < calls.index("install:fork-1.4.0-1")
    assert calls[-2:] == ["start", "health:True"]


def test_invalid_ref_is_refused(tmp_path):
    install = Install(tmp_path)
    status = install.run(ref="../x")

    assert status["state"] == "failed"
    assert "Invalid release name" in status["message"]
    assert install.calls == []


def test_no_request_does_nothing(tmp_path):
    install = Install(tmp_path)
    args = [PWSH, "-NoProfile", "-File", str(HARNESS), "-UpdateScript", str(UPDATE_SCRIPT), "-Root", str(tmp_path)]
    result = subprocess.run(args, capture_output=True, text=True, timeout=120, check=False)

    assert result.returncode == 0, result.stderr
    assert not (tmp_path / "deploy" / "status.json").exists()
    assert install.tag == "fork-1.4.0-1"
