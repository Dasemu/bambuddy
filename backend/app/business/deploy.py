"""Deploy requests handed to the host's updater.

The web service never runs the deploy itself. It only writes ``request.json``
into the shared deploy directory, and the updater writes ``status.json`` and
``last.log`` back into the same directory.

- Linux (deploy/fork/): the web service keeps NoNewPrivileges and has no sudo.
  The ``bambuddy-fork-deploy.path`` unit sees the file and starts the
  root-owned oneshot service, which runs ``deploy/fork/update.sh``.
- Windows installer: nothing can watch a file, so the service (LocalSystem)
  registers and starts the ``BambuddyForkUpdate`` scheduled task, which runs
  ``windows/update.ps1`` outside the service's process tree. That script
  downloads the fork's installer from its GitHub releases and installs it, with
  a database backup first and a rollback if the new version does not start.
"""

import json
import os
import re
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from backend.app.business.config import deploy_dir, fork_github_repo, is_windows_installer_install
from backend.app.core.config import settings as app_settings

REQUEST_FILE = "request.json"
STATUS_FILE = "status.json"
LOG_FILE = "last.log"
LOG_TAIL_LINES = 200
BUILD_INFO_FILE = Path(__file__).with_name("build_info.json")
WINDOWS_SCRIPTS = Path(__file__).with_name("windows")
WINDOWS_LAUNCH_TIMEOUT = 60
STALE_REQUEST_SECONDS = 600

# Branch or tag names only: no options, no ranges, no path tricks.
_REF_PATTERN = re.compile(r"^(?!-)(?!.*\.\.)[A-Za-z0-9._/-]{1,100}$")


class DeployError(Exception):
    """A deploy request that cannot be accepted."""


def is_valid_ref(ref: str) -> bool:
    return bool(_REF_PATTERN.match(ref)) and not ref.endswith((".lock", "/"))


def _read_json(path: Path) -> dict[str, Any] | None:
    try:
        # utf-8-sig: Windows PowerShell 5.1 likes to write a byte-order mark.
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _tail(path: Path, lines: int) -> str:
    try:
        content = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    return "\n".join(content.splitlines()[-lines:])


def _is_stale(path: Path) -> bool:
    try:
        age = datetime.now(timezone.utc).timestamp() - path.stat().st_mtime
    except OSError:
        return False
    return age > STALE_REQUEST_SECONDS


def build_info() -> dict[str, Any] | None:
    """Tag and commit stamped into a Windows installer build, if any."""
    return _read_json(BUILD_INFO_FILE)


def _start_windows_update(directory: Path) -> None:
    """Register and start the scheduled task that runs windows/update.ps1."""
    system_root = os.environ.get("SYSTEMROOT", r"C:\Windows")
    powershell = Path(system_root) / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
    command = [
        str(powershell),
        "-NoProfile",
        "-NonInteractive",
        "-ExecutionPolicy",
        "Bypass",
        "-File",
        str(WINDOWS_SCRIPTS / "start-update.ps1"),
        "-DeployDir",
        str(directory),
        "-AppDir",
        str(app_settings.app_dir),
        "-DataDir",
        str(app_settings.base_dir),
        "-Repo",
        fork_github_repo(),
    ]
    try:
        result = subprocess.run(  # noqa: S603 - fixed executable and arguments, no shell
            command, capture_output=True, text=True, timeout=WINDOWS_LAUNCH_TIMEOUT, check=False
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise DeployError(f"Could not start the Windows updater: {exc}") from exc
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "").strip()[-500:]
        raise DeployError(f"Could not start the Windows updater: {detail or f'exit code {result.returncode}'}")


def request_deploy(ref: str, requested_by: str | None, base: Path | None = None) -> dict[str, Any]:
    """Write a deploy request and, on Windows, start the updater task.

    On Windows ``main`` (or ``latest``) means the newest release of the fork;
    any other ref names a release tag.
    """
    if not is_valid_ref(ref):
        raise DeployError(f"Invalid branch or tag name: {ref!r}")
    directory = base or deploy_dir()
    windows = is_windows_installer_install()
    if windows:
        directory.mkdir(parents=True, exist_ok=True)
    if not directory.is_dir():
        raise DeployError(
            f"Deploy directory {directory} does not exist; install the fork deploy units (deploy/fork/install.sh)."
        )
    request_path = directory / REQUEST_FILE
    if windows and _is_stale(request_path):
        # The task deletes the request as soon as it starts; one left behind
        # means it never ran, and must not block the button for ever.
        request_path.unlink(missing_ok=True)
    if request_path.exists():
        raise DeployError("A deploy is already pending.")
    status = _read_json(directory / STATUS_FILE)
    if status and status.get("state") == "running":
        raise DeployError("A deploy is already running.")

    request = {
        "ref": ref,
        "requested_by": requested_by,
        "requested_at": datetime.now(timezone.utc).isoformat(),
    }
    tmp_path = directory / f".{REQUEST_FILE}.tmp"
    tmp_path.write_text(json.dumps(request), encoding="utf-8")
    os.replace(tmp_path, request_path)  # atomic: the path unit never sees half a file
    if windows:
        try:
            _start_windows_update(directory)
        except DeployError:
            request_path.unlink(missing_ok=True)
            raise
    return request


def deploy_status(base: Path | None = None) -> dict[str, Any]:
    """Pending request, last status and the tail of the last deploy log."""
    directory = base or deploy_dir()
    windows = is_windows_installer_install()
    return {
        "configured": windows or directory.is_dir(),
        "platform": "windows" if windows else "linux",
        "installed": build_info(),
        "pending": _read_json(directory / REQUEST_FILE),
        "status": _read_json(directory / STATUS_FILE),
        "log_tail": _tail(directory / LOG_FILE, LOG_TAIL_LINES),
    }
