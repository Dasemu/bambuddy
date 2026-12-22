"""Environment-driven settings for the fork's business module."""

import os
import sys
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from backend.app.core.config import settings as app_settings

_TRUE_VALUES = frozenset({"1", "true", "yes", "on"})


def _env_flag(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None or raw.strip() == "":
        return default
    return raw.strip().lower() in _TRUE_VALUES


def is_windows_installer_install() -> bool:
    """Whether this runs from the Windows installer layout (no git checkout).

    Same test as upstream's updater: Windows, and no ``.git`` next to the app.
    """
    return sys.platform == "win32" and not (Path(app_settings.app_dir) / ".git").exists()


def block_upstream_updater() -> bool:
    """Whether the upstream in-app updater must be blocked.

    The upstream updater runs ``git reset --hard <upstream tag>``, which would
    replace this fork with plain upstream; on Windows it points at upstream's
    installer, which would do the same. Off unless set on Linux, so upstream's
    own updater tests keep passing unchanged; deploy/fork/install.sh and
    update.sh always write ``FORK_BLOCK_UPSTREAM_UPDATER=true`` into the
    production .env. On by default for the fork's Windows installer, which has
    no .env to write it into.
    """
    return _env_flag("FORK_BLOCK_UPSTREAM_UPDATER", is_windows_installer_install())


DEFAULT_GITHUB_REPO = "Dasemu/bambuddy"


def fork_github_repo() -> str:
    """GitHub repository whose releases carry the fork's Windows installer."""
    return (os.environ.get("FORK_GITHUB_REPO") or "").strip() or DEFAULT_GITHUB_REPO


def deploy_dir() -> Path:
    """Directory shared with the systemd deploy units (request, status, log)."""
    override = os.environ.get("FORK_DEPLOY_DIR")
    if override:
        return Path(override)
    return Path(app_settings.base_dir) / "fork-deploy"


DEFAULT_TIMEZONE = "Europe/Madrid"


def business_timezone() -> ZoneInfo:
    """Zone that decides which month a print or sale belongs to.

    ``FORK_TIMEZONE``, else ``TZ``, else Europe/Madrid. Stored times are UTC.
    """
    for name in (os.environ.get("FORK_TIMEZONE"), os.environ.get("TZ"), DEFAULT_TIMEZONE):
        if name and name.strip():
            try:
                return ZoneInfo(name.strip().lstrip(":"))
            except (ZoneInfoNotFoundError, ValueError):
                continue
    return ZoneInfo("UTC")
