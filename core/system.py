"""Operating system helpers: opening files and folders, reading the clipboard."""

from __future__ import annotations

import logging
import os
import subprocess
import sys
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)


def _open(target: str) -> None:
    if sys.platform == "win32":
        os.startfile(target)  # type: ignore[attr-defined]
    elif sys.platform == "darwin":
        subprocess.run(["open", target], check=False)
    else:
        subprocess.run(["xdg-open", target], check=False)


def open_folder(path: Path) -> None:
    """Opens a folder in the file manager."""
    _open(str(Path(path).resolve()))


def open_file(path: Path) -> None:
    """Opens a file with the system's default application."""
    _open(str(Path(path).resolve()))


def show_in_folder(path: Path) -> None:
    """Opens the folder of a file and selects the file where the OS allows it."""
    file_path = Path(path).resolve()
    if sys.platform == "win32" and file_path.exists():
        subprocess.run(["explorer", "/select,", str(file_path)], check=False)
        return
    open_folder(file_path.parent)


def read_clipboard_text() -> Optional[str]:
    """Returns the clipboard text, or None when it can't be read.

    Windows only (the main platform); elsewhere clipboard watching is off.
    """
    if sys.platform != "win32":
        return None
    try:
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        user32.GetClipboardData.restype = wintypes.HANDLE
        kernel32.GlobalLock.restype = wintypes.LPVOID
        kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
        kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
        CF_UNICODETEXT = 13
        if not user32.IsClipboardFormatAvailable(CF_UNICODETEXT):
            return None
        if not user32.OpenClipboard(None):
            return None
        try:
            handle = user32.GetClipboardData(CF_UNICODETEXT)
            if not handle:
                return None
            pointer = kernel32.GlobalLock(handle)
            if not pointer:
                return None
            try:
                return ctypes.wstring_at(pointer)
            finally:
                kernel32.GlobalUnlock(handle)
        finally:
            user32.CloseClipboard()
    except Exception as exc:
        logger.debug("Clipboard could not be read: %r", exc)
        return None


def clipboard_sequence() -> Optional[int]:
    """A number Windows raises on every copy, even when the same text is
    copied again; None where it is not available."""
    if sys.platform != "win32":
        return None
    try:
        import ctypes

        return int(ctypes.windll.user32.GetClipboardSequenceNumber())
    except Exception:
        return None


def clipboard_supported() -> bool:
    return sys.platform == "win32"
