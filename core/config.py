"""Configuration module that manages the application settings."""

from __future__ import annotations

import json
import locale
import os
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path


CONFIG_DIR = Path.home() / ".medya_indirici"
CONFIG_FILE = CONFIG_DIR / "settings.json"


def _app_base_dir() -> Path:
    """Returns the base folder the application is running from.

    When running from source, this is the project folder that contains
    main.py. If the app is packaged as an .exe with PyInstaller, __file__
    points to a temporary folder, so the folder next to the .exe is used
    instead (sys.frozen).
    """
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    # This file lives in core/, so the app folder is one level up.
    return Path(__file__).resolve().parent.parent


# Log files are written to the "logs/" folder inside the project (see
# main.py). The folder is not tracked by git (.gitignore) and is created
# when the application starts.
LOG_DIR = _app_base_dir() / "logs"

# Folder of the files shipped with the app (web/ interface, translations).
# In a PyInstaller build they are unpacked to sys._MEIPASS; from source it is
# the project folder.
RESOURCE_DIR = Path(getattr(sys, "_MEIPASS", _app_base_dir()))


# Languages that have translations in i18n.py.
_SUPPORTED_LANGUAGES = ("tr", "en", "de", "es")
# Windows reports locale names such as "Turkish_Türkiye" instead of "tr_TR".
_LANGUAGE_NAMES = {"turkish": "tr", "english": "en", "german": "de", "spanish": "es"}


def _detect_system_language() -> str:
    """Picks the UI language for a first run from the operating system's language.

    Falls back to English when the system language isn't supported. Only used
    when there is no saved settings.json yet; after that the saved choice wins.
    """
    candidates: list[str] = []
    if sys.platform == "win32":
        try:
            import ctypes

            buffer = ctypes.create_unicode_buffer(85)
            if ctypes.windll.kernel32.GetUserDefaultLocaleName(buffer, 85):  # e.g. "tr-TR"
                candidates.append(buffer.value)
        except Exception:
            pass
    try:
        candidates.append(locale.getlocale()[0] or "")
    except Exception:
        pass
    candidates.extend(os.environ.get(name, "") for name in ("LC_ALL", "LC_MESSAGES", "LANG"))

    for candidate in candidates:
        code = candidate.replace("-", "_").split("_")[0].split(".")[0].lower()
        code = _LANGUAGE_NAMES.get(code, code)
        if code in _SUPPORTED_LANGUAGES:
            return code
    return "en"


@dataclass
class AppSettings:
    """Persistent application settings."""

    theme: str = "system"
    language: str = field(default_factory=_detect_system_language)
    output_dir: str = ""
    default_format: str = "MP4"
    default_quality_key: str = "quality_best"
    default_audio_quality_key: str = "audio_320"
    open_folder_after_download: bool = False
    embed_thumbnail: bool = True
    filename_template: str = "%(title)s"
    concurrent_fragments: int = 4

    # How many videos are downloaded in parallel (number of TaskQueueManager
    # workers). Different from concurrent_fragments, which is the fragment
    # parallelism of a single video.
    concurrent_downloads: int = 2

    # 'auto' (Firefox -> Brave -> Chrome -> Edge, in that order), 'disabled',
    # 'firefox'/'brave'/'chrome'/'edge', or 'file' (uses cookie_file_path).
    cookie_source: str = "auto"
    cookie_file_path: str = ""

    # CustomTkinter color theme. Only read at startup; changing it while the
    # app is running does not update existing widgets, so settings_dialog.py
    # shows a "restart required" notice when it changes.
    color_theme: str = "blue"

    # Path of a custom image shown as the main window background.
    background_image_path: str = ""

    # Whether to show an in-app popup when a download completes.
    notify_on_complete: bool = True

    # Automatically detect links to known platforms copied to the clipboard.
    clipboard_autodetect: bool = False

    # Whether to play a sound when a download becomes COMPLETED/FAILED
    # (independent of notify_on_complete).
    sound_notifications: bool = True

    success_sound_path: str = ""
    error_sound_path: str = ""

    # Volume multiplier between 0.0 and 1.0. Only applies when a custom sound
    # file is selected.
    success_sound_volume: float = 1.0
    error_sound_volume: float = 1.0

    # Whether subtitles are downloaded by default (see task_queue.py
    # DownloadTask / downloader.py download_media). When disabled,
    # subtitle_langs is not used.
    download_subtitles: bool = False
    # If empty, downloader.py falls back to its own default (["en"]).
    subtitle_langs: list[str] = field(default_factory=list)

    # 0 = unlimited. Otherwise passed to yt-dlp as 'ratelimit' in KB/s.
    speed_limit_kbps: int = 0

    # When the window close (X) button is pressed, minimize to the system
    # tray instead of exiting completely (see ui.py _on_close). If pystray is
    # not installed this setting has no effect and normal close behavior is used.
    minimize_to_tray: bool = True

    # What the window's close (X) button does in the new interface:
    # "ask" (dialog with an "always ask" box), "tray" or "quit".
    # minimize_to_tray above is still used by the classic interface.
    close_action: str = "ask"
    tour_done: bool = False  # the first-run tour (web/app.js startTour) was shown

    # Check PyPI for a newer yt-dlp when the app starts (new interface).
    auto_update_check: bool = True

    # Accept pages sent by the NYXPULL browser extension (desktop/link_server.py,
    # listens on 127.0.0.1 only).
    browser_extension: bool = True

    # Last options used on the Pull screen (new interface).
    sponsorblock: str = "off"
    embed_metadata: bool = False

    def __post_init__(self) -> None:
        if not self.output_dir:
            self.output_dir = str(Path.home() / "Downloads")


def load_settings() -> AppSettings:
    """Loads settings from disk; returns the defaults if the file doesn't exist."""
    if not CONFIG_FILE.exists():
        return AppSettings()

    try:
        data = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
        known = {f.name for f in AppSettings.__dataclass_fields__.values()}  # type: ignore[attr-defined]
        filtered = {k: v for k, v in data.items() if k in known}
        return AppSettings(**filtered)
    except (json.JSONDecodeError, TypeError, ValueError):
        return AppSettings()


def save_settings(settings: AppSettings) -> None:
    """Saves the settings to disk."""
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    CONFIG_FILE.write_text(
        json.dumps(asdict(settings), indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
