"""Deploy requests handed to the systemd units in deploy/fork/.

The web service never runs the deploy itself: it keeps NoNewPrivileges and has
no sudo. It only writes ``request.json`` into the shared deploy directory. The
``bambuddy-fork-deploy.path`` unit sees the file and starts the root-owned
oneshot service, which runs ``deploy/fork/update.sh`` and writes
``status.json`` and ``last.log`` back into the same directory.
"""

import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from backend.app.business.config import deploy_dir

REQUEST_FILE = "request.json"
STATUS_FILE = "status.json"
LOG_FILE = "last.log"
LOG_TAIL_LINES = 200

# Branch or tag names only: no options, no ranges, no path tricks.
_REF_PATTERN = re.compile(r"^(?!-)(?!.*\.\.)[A-Za-z0-9._/-]{1,100}$")


class DeployError(Exception):
    """A deploy request that cannot be accepted."""


def is_valid_ref(ref: str) -> bool:
    return bool(_REF_PATTERN.match(ref)) and not ref.endswith((".lock", "/"))


def _read_json(path: Path) -> dict[str, Any] | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _tail(path: Path, lines: int) -> str:
    try:
        content = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    return "\n".join(content.splitlines()[-lines:])


def request_deploy(ref: str, requested_by: str | None, base: Path | None = None) -> dict[str, Any]:
    """Write a deploy request for the systemd path unit to pick up."""
    if not is_valid_ref(ref):
        raise DeployError(f"Invalid branch or tag name: {ref!r}")
    directory = base or deploy_dir()
    if not directory.is_dir():
        raise DeployError(
            f"Deploy directory {directory} does not exist; install the fork deploy units (deploy/fork/install.sh)."
        )
    request_path = directory / REQUEST_FILE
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
    return request


def deploy_status(base: Path | None = None) -> dict[str, Any]:
    """Pending request, last status and the tail of the last deploy log."""
    directory = base or deploy_dir()
    return {
        "configured": directory.is_dir(),
        "pending": _read_json(directory / REQUEST_FILE),
        "status": _read_json(directory / STATUS_FILE),
        "log_tail": _tail(directory / LOG_FILE, LOG_TAIL_LINES),
    }
