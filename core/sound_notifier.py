"""Configurable sound notification module.

Does not depend on Tkinter (same principle as downloader.py/history_manager.py).

Playback priority:
1) pygame.mixer - if installed.
2) On Windows, PowerShell + WPF MediaPlayer - a modern Windows audio API that
   needs no pip install (supports .wav and .mp3).
3) winsound / MCI - last-resort native fallback.
4) System default (MessageBeep etc.) - when sound_path is empty.

Playing a sound must never interrupt or crash the download flow - all
functions fail silently (try/except) and never raise.
"""

from __future__ import annotations

import logging
import os
import sys
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)

WINDOWS_MEDIA_DIR = Path("C:/Windows/Media")

_pygame_mixer = None  # lazily initialized by _get_mixer() on first use
_pygame_import_failed = False
_pygame_init_failed = False

_current_process = None  # the PowerShell/MediaPlayer process that is currently playing
_current_pygame_sound = None  # the pygame.mixer.Sound object that is currently playing


def _terminal_bell() -> None:
    """Writes the terminal bell character to the REAL stdout (if there is one).

    sys.__stdout__ is used because sys.stdout is redirected into the log files.
    """
    if sys.__stdout__ is not None:
        try:
            sys.__stdout__.write("\a")
            sys.__stdout__.flush()
        except Exception:
            pass


def stop() -> None:
    """Stops the notification sound that is currently playing (if any)."""
    global _current_process, _current_pygame_sound

    if _current_process is not None and _current_process.poll() is None:
        try:
            _current_process.terminate()
        except Exception as exc:
            logger.warning("Could not stop the playing process (harmless): %r", exc)
    _current_process = None

    if _current_pygame_sound is not None:
        try:
            _current_pygame_sound.stop()
        except Exception as exc:
            logger.warning("Could not stop the pygame sound (harmless): %r", exc)
    _current_pygame_sound = None


def _get_mixer():
    """Lazily imports and initializes pygame.mixer.

    Returns None on failure and doesn't try again; when the caller sees None
    it falls back to the native methods.
    """
    global _pygame_mixer, _pygame_import_failed, _pygame_init_failed

    if _pygame_import_failed or _pygame_init_failed:
        return None
    if _pygame_mixer is not None:
        return _pygame_mixer

    try:
        import pygame.mixer as mixer
    except ImportError:
        _pygame_import_failed = True
        return None

    try:
        mixer.init()
    except Exception as exc:
        _pygame_init_failed = True
        logger.warning("pygame.mixer could not be initialized (harmless, falling back to native methods): %r", exc)
        return None

    _pygame_mixer = mixer
    return _pygame_mixer


def list_windows_system_sounds() -> list[tuple[str, str]]:
    """Lists the Windows .wav sounds under C:\\Windows\\Media\\.

    Returns: [(display_name, full_path), ...] - the list is only non-empty on
    Windows when the folder actually exists; otherwise it is empty.
    """
    if sys.platform != "win32" or not WINDOWS_MEDIA_DIR.exists():
        return []

    sounds: list[tuple[str, str]] = []
    try:
        for wav_path in sorted(WINDOWS_MEDIA_DIR.glob("*.wav")):
            display_name = wav_path.stem.replace("Windows ", "").replace("-", " ")
            sounds.append((display_name, str(wav_path)))
    except OSError as exc:
        logger.warning("Could not read the Windows sound folder: %r", exc)
    return sounds


def play_success(sound_path: Optional[str] = None, volume: float = 1.0) -> None:
    """Sound played when a download completes successfully.

    If sound_path is empty/None it falls back to the system default; in that
    case volume can't be applied.
    """
    _play(sound_path, success=True, volume=volume)


def play_error(sound_path: Optional[str] = None, volume: float = 1.0) -> None:
    """Sound played when a download fails. See play_success."""
    _play(sound_path, success=False, volume=volume)


def _play(sound_path: Optional[str], success: bool, volume: float = 1.0) -> None:
    volume = max(0.0, min(1.0, volume))
    try:
        if sound_path and Path(sound_path).exists():
            _play_file(sound_path, volume)
        elif (default_file := _windows_event_sound(success)) is not None:
            # The file Windows itself plays for this event: unlike MessageBeep,
            # it can be played at the chosen volume.
            _play_file(default_file, volume)
        else:
            _play_system_default(success)
    except Exception as exc:
        logger.warning("Could not play the sound (harmless): %r", exc)


def _play_file(path: str, volume: float = 1.0) -> None:
    """Plays a specific sound file (.wav or .mp3) at the given volume.

    Note: winsound.PlaySound has no volume parameter - volume can't be applied
    only when every other method fails and this last-resort .wav branch is
    reached. The pygame, PowerShell/MediaPlayer and MCI paths all support volume.
    """
    global _current_pygame_sound

    mixer = _get_mixer()
    if mixer is not None:
        try:
            stop()
            sound = mixer.Sound(path)
            sound.set_volume(volume)
            sound.play()
            _current_pygame_sound = sound
            return
        except Exception as exc:
            logger.warning("Could not play with pygame (%r), falling back to other methods: %r", exc, path)

    if sys.platform == "win32" and _play_via_powershell_mediaplayer(path, volume):
        return

    _play_file_native(path, volume)


def _play_via_powershell_mediaplayer(path: str, volume: float = 1.0) -> bool:
    """Uses WPF's System.Windows.Media.MediaPlayer class through a separate,
    detached PowerShell process - it can play both .wav and .mp3, and volume
    is supported through MediaPlayer.Volume (0.0-1.0).

    subprocess.Popen (fire-and-forget) is used; we can only verify that the
    process could be started, not that sound is actually playing. The file
    duration is read from NaturalDuration and waited for, capped at 30 seconds.
    """
    global _current_process
    try:
        import subprocess

        stop()

        escaped_path = path.replace("'", "''")
        volume_clamped = max(0.0, min(1.0, volume))
        script = (
            "Add-Type -AssemblyName PresentationCore; "
            f"$p = New-Object System.Windows.Media.MediaPlayer; "
            f"$p.Volume = {volume_clamped}; "
            f"$p.Open([uri]'{escaped_path}'); "
            "$p.Play(); "
            "$waited = 0; "
            "while (-not $p.NaturalDuration.HasTimeSpan -and $waited -lt 3000) { "
            "Start-Sleep -Milliseconds 100; $waited += 100 }; "
            "if ($p.NaturalDuration.HasTimeSpan) { "
            "$durationMs = [Math]::Min($p.NaturalDuration.TimeSpan.TotalMilliseconds, 30000) "
            "} else { $durationMs = 3000 }; "
            "Start-Sleep -Milliseconds $durationMs; "
            "$p.Close()"
        )
        _current_process = subprocess.Popen(
            ["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", script],
            creationflags=subprocess.CREATE_NO_WINDOW,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        return True
    except Exception as exc:
        logger.warning("Could not start PowerShell MediaPlayer: %r", exc)
        return False


def _play_file_native(path: str, volume: float = 1.0) -> None:
    """The oldest native mechanism (winsound/MCI), used when PowerShell/
    MediaPlayer isn't available - truly the last resort.

    winsound.PlaySound has no volume parameter - in the .wav branch volume is
    silently ignored. In the MCI branch (.mp3, and the .wav fallback when
    winsound fails) volume is supported.
    """
    if sys.platform == "win32":
        ext = Path(path).suffix.lower()

        if ext == ".mp3":
            if not _play_via_mci(path, volume):
                logger.warning("Could not play the MP3 (native MCI failed too): %r", path)
            return

        try:
            import winsound

            winsound.PlaySound(path, winsound.SND_FILENAME | winsound.SND_ASYNC)
        except Exception as exc:
            logger.warning("winsound failed (%r), trying MCI: %r", exc, path)
            if not _play_via_mci(path, volume):
                logger.warning("Native MCI failed as well: %r", path)
    elif sys.platform == "darwin":
        import subprocess

        subprocess.run(["afplay", "-v", str(volume), path], check=False)
    else:
        import subprocess

        players_with_volume = [
            ("paplay", ["--volume", str(int(volume * 65536))]),
            ("ffplay", ["-nodisp", "-autoexit", "-volume", str(int(volume * 100))]),
        ]
        for player, volume_args in players_with_volume:
            try:
                subprocess.run([player, *volume_args, path], check=False, capture_output=True)
                return
            except FileNotFoundError:
                continue
        try:
            subprocess.run(["aplay", path], check=False, capture_output=True)
            return
        except FileNotFoundError:
            pass
        _terminal_bell()


_MCI_ALIAS = "claude_video_downloader_notify"


def _play_via_mci(path: str, volume: float = 1.0) -> bool:
    """Plays sound through the Windows Media Control Interface (winmm.dll) -
    the last resort when pygame and PowerShell/MediaPlayer are unavailable.
    """
    if sys.platform != "win32":
        return False
    try:
        import ctypes

        winmm = ctypes.windll.winmm
        winmm.mciSendStringW(f"close {_MCI_ALIAS}", None, 0, None)
        open_cmd = f'open "{path}" alias {_MCI_ALIAS}'
        result = winmm.mciSendStringW(open_cmd, None, 0, None)
        if result != 0:
            logger.warning("MCI open failed (code %s): %r", result, path)
            return False

        volume_int = int(max(0.0, min(1.0, volume)) * 1000)
        winmm.mciSendStringW(f"setaudio {_MCI_ALIAS} volume to {volume_int}", None, 0, None)

        result = winmm.mciSendStringW(f"play {_MCI_ALIAS}", None, 0, None)
        if result != 0:
            logger.warning("MCI play failed (code %s): %r", result, path)
            winmm.mciSendStringW(f"close {_MCI_ALIAS}", None, 0, None)
            return False
        return True
    except Exception as exc:
        logger.warning("Playback through MCI failed: %r", exc)
        return False


def _windows_event_sound(success: bool) -> Optional[str]:
    """Path of the .wav set in Windows for "Asterisk" (success) or "Critical Stop" (error)."""
    if sys.platform != "win32":
        return None
    try:
        import winreg

        event = "SystemAsterisk" if success else "SystemHand"
        key_path = rf"AppEvents\Schemes\Apps\.Default\{event}\.Current"
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path) as key:
            value, _ = winreg.QueryValueEx(key, "")
        path = os.path.expandvars(str(value or ""))
        if path and not os.path.isabs(path):
            path = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "Media", path)
        return path if path and Path(path).is_file() else None
    except OSError:
        return None


def _play_system_default(success: bool) -> None:
    """Zero-configuration fallback used when no sound_path was selected."""
    if sys.platform == "win32":
        import winsound

        winsound.MessageBeep(winsound.MB_ICONASTERISK if success else winsound.MB_ICONHAND)
    elif sys.platform == "darwin":
        import subprocess

        sound_file = "Glass.aiff" if success else "Basso.aiff"
        subprocess.run(["afplay", f"/System/Library/Sounds/{sound_file}"], check=False)
    else:
        _terminal_bell()
