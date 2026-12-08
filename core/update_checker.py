"""Module that checks for yt-dlp updates and runs the update.

Not tied to the UI, just a data/operation layer - ui.py calls it in a
background thread and moves the result to the main thread with
`self.after(0, ...)`.

IMPORTANT: yt-dlp is imported here as a pip PACKAGE (not a standalone .exe
distribution), so yt-dlp's own `-U` CLI feature doesn't work here. The right
way to update is `pip install --upgrade yt-dlp`.

NOTE: even if the update succeeds, the old yt_dlp module that is already
imported in the running Python process doesn't change - the application has
to be restarted; no automatic restart is performed here.
"""

from __future__ import annotations

import json
import logging
import subprocess
import sys
import urllib.request
from dataclasses import dataclass
from typing import Optional

logger = logging.getLogger(__name__)

PYPI_URL = "https://pypi.org/pypi/yt-dlp/json"
_REQUEST_TIMEOUT = 8


@dataclass
class UpdateCheckResult:
    """The result returned by is_update_available()."""

    installed_version: Optional[str]
    latest_version: Optional[str]
    update_available: bool
    error: Optional[str] = None


def get_installed_version() -> Optional[str]:
    """Returns the version of the currently imported yt_dlp; None if it can't be read."""
    try:
        import yt_dlp

        return yt_dlp.version.__version__
    except Exception as exc:
        logger.warning("Could not read the installed yt-dlp version: %r", exc)
        return None


def _fetch_latest_version() -> Optional[str]:
    """Fetches the latest published yt-dlp version from the PyPI JSON API."""
    try:
        with urllib.request.urlopen(PYPI_URL, timeout=_REQUEST_TIMEOUT) as response:
            data = json.loads(response.read().decode("utf-8"))
        return data.get("info", {}).get("version")
    except Exception as exc:
        logger.warning("Could not query the latest version from PyPI: %r", exc)
        return None


def _version_key(version: str) -> tuple:
    """'2026.12.06' and '2026.12.6' -> (2026, 12, 6).

    yt-dlp writes its own version with leading zeros, while PyPI shows the
    normalized form without them, so the two strings never match even when
    they are the same release. Comparing numbers fixes the endless "update
    available" message.
    """
    parts = []
    for piece in str(version).split("."):
        digits = "".join(ch for ch in piece if ch.isdigit())
        parts.append(int(digits) if digits else 0)
    return tuple(parts)


def is_update_available() -> UpdateCheckResult:
    """Compares the installed version with the latest one on PyPI.

    yt-dlp versions use the 'YYYY.MM.DD' format; they are compared as numbers
    (see _version_key), so no extra dependency is needed.
    """
    installed = get_installed_version()
    latest = _fetch_latest_version()

    if installed is None or latest is None:
        return UpdateCheckResult(
            installed_version=installed,
            latest_version=latest,
            update_available=False,
            error="Could not get version information (a network problem or PyPI being unreachable, perhaps).",
        )

    return UpdateCheckResult(
        installed_version=installed,
        latest_version=latest,
        update_available=_version_key(latest) > _version_key(installed),
    )


def run_update() -> tuple[bool, str]:
    """Runs `pip install --upgrade yt-dlp`. Returns (success, log_text)."""
    if getattr(sys, "frozen", False):
        # In the packaged .exe yt-dlp is built in and pip is not available;
        # a newer yt-dlp comes with a new release of the app.
        return False, "frozen"
    try:
        result = subprocess.run(
            [sys.executable, "-m", "pip", "install", "--upgrade", "yt-dlp[default]"],
            capture_output=True,
            text=True,
            timeout=120,
        )
        log = (result.stdout or "") + (result.stderr or "")
        if result.returncode != 0:
            logger.error("yt-dlp update failed (exit code %s)", result.returncode)
        return result.returncode == 0, log
    except Exception as exc:
        logger.exception("Unexpected error while running the yt-dlp update")
        return False, f"An unexpected error occurred while running the update: {exc!r}"
