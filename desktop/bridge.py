"""Bridge between the HTML interface (web/) and the Python application logic.

pywebview exposes the public methods of `Api` to JavaScript as
`window.pywebview.api.<name>(...)`; every call returns a Promise. Each call
runs on its own thread, so slow work (analysis) does not freeze the window.

Python -> JavaScript events go through `window.NYX.emit(name, data)`.
Everything sent either way is plain JSON (dicts, lists, strings, numbers).
Errors are returned as {"ok": False, "error_key": ..., "error": ...} so the
interface can show them in the user's language.
"""

from __future__ import annotations

import json
import logging
import shutil
import subprocess
import sys
import threading
import time
import webbrowser
from dataclasses import asdict, fields
from pathlib import Path
from typing import Any, Optional

from core import queue_store, sound_notifier, spotify, system, tagger, update_checker
from core.config import AppSettings, load_settings, save_settings
from core.downloader import (
    FILENAME_TOKENS,
    PlaylistInfo,
    VideoInfo,
    check_ffmpeg,
    outtmpl_to_template,
    parse_timestamp,
    parse_urls,
    template_to_outtmpl,
)
from core.history_manager import HistoryEntry, HistoryManager
from core.i18n import AUDIO_FORMATS, AUDIO_QUALITY_KEYS, VIDEO_FORMATS, VIDEO_QUALITY_KEYS, I18n
from core.providers import ProviderRegistry
from yt_dlp.utils import sanitize_filename
from core.task_queue import DownloadTask, TaskQueueManager, TaskStatus
from desktop.link_server import LinkServer

logger = logging.getLogger(__name__)

APP_NAME = "NYXPULL"
RELEASES_URL = "https://github.com/Polinzfr/NYXPULL/releases"
REPO_URL = "https://github.com/Polinzfr/NYXPULL"

# Progress events are sent at most this often per task (seconds); status
# changes (started, paused, finished, ...) are always sent at once.
_PROGRESS_INTERVAL = 0.25
_CLIPBOARD_INTERVAL = 1.0
_FINISHED = (TaskStatus.COMPLETED, TaskStatus.FAILED, TaskStatus.CANCELLED)


def _error_payload(exc: BaseException) -> dict:
    return {
        "ok": False,
        "error_key": getattr(exc, "key", None) or "err_unexpected",
        "error_params": {k: str(v) for k, v in (getattr(exc, "params", None) or {}).items()},
        "error": str(exc),
    }


def _literal_outtmpl(name: object) -> str:
    """A fixed file name (e.g. "Artist - Title" for Spotify songs) as a yt-dlp template."""
    text = sanitize_filename(str(name or "").strip(), restricted=False)
    return text.replace("%", "%%") if text else ""


def _video_to_dict(info: VideoInfo) -> dict:
    return {
        "kind": "video",
        "title": info.title,
        "duration": info.duration,
        "thumbnail": info.thumbnail_url,
        "platform": info.platform,
        "upload_date": info.upload_date_raw,
        "channel": info.channel,
        "views": info.view_count,
        "likes": info.like_count,
        "tags": info.tags,
        "error": info.error,
    }


def _playlist_to_dict(info: PlaylistInfo) -> dict:
    return {
        "kind": "playlist",
        "source": info.source,
        "title": info.title,
        "channel": info.uploader,
        "count": info.entry_count,
        "thumbnail": info.thumbnail_url,
        "entries": [
            {
                "index": e.index,
                "title": e.title,
                "duration": e.duration,
                "url": e.url,
                "thumbnail": e.thumbnail_url,
                "tags": e.tags,
            }
            for e in info.entries
        ],
    }


class Api:
    """Methods callable from JavaScript (names without a leading underscore)."""

    def __init__(self) -> None:
        self._window = None
        self._settings: AppSettings = load_settings()
        self._history = HistoryManager()
        self._last_progress: dict[str, float] = {}
        self._lock = threading.Lock()
        self._quitting = False
        self._tray = None
        self._tray_noticed = False
        self._link_server = LinkServer(_ExtensionAdapter(self))
        # Extension downloads: the extension's request id -> task id, or "opened"
        # when the link was shown in the app instead (a list, or an error).
        self._ext_refs: dict[str, str] = {}
        self._queue = TaskQueueManager(
            on_task_update=self._on_task_update,
            dispatch_to_main_thread=lambda fn: fn(),
            max_workers=max(1, int(self._settings.concurrent_downloads or 2)),
        )

    # ------------------------------------------------------------------
    # Setup (called from desktop/app.py, not from JavaScript)
    # ------------------------------------------------------------------
    def _attach(self, window) -> None:
        self._window = window
        self._queue.start()

    def _on_ready(self) -> None:
        """Runs once the page has loaded: restores the saved queue and starts
        the background watchers."""
        self._restore_queue()
        threading.Thread(target=self._clipboard_loop, name="ClipboardWatch", daemon=True).start()
        if self._tray_available():
            self._start_tray()  # visible while the app runs, not only when it is hidden
        self._sync_link_server()

    def _emit(self, name: str, data: Any) -> None:
        window = self._window
        if window is None:
            return
        try:
            payload = json.dumps(data, ensure_ascii=False, default=str)
            window.evaluate_js(f"window.NYX && window.NYX.emit({json.dumps(name)}, {payload})")
        except Exception as exc:  # window closing, page reloading, ...
            logger.debug("Could not send %s to the page: %r", name, exc)

    # ------------------------------------------------------------------
    # State
    # ------------------------------------------------------------------
    def get_state(self) -> dict:
        """Everything the interface needs on start."""
        try:
            check_ffmpeg()
            ffmpeg_ok = True
        except Exception:
            ffmpeg_ok = False
        return {
            "app": APP_NAME,
            "desktop": True,
            "settings": self._settings_dict(),
            "engine": update_checker.get_installed_version(),
            "ffmpeg": ffmpeg_ok,
            "node": shutil.which("node") is not None or shutil.which("deno") is not None,
            "clipboard_supported": system.clipboard_supported(),
            "tray_supported": self._tray_available(),
            "system_sounds": [{"name": name, "path": path} for name, path in sound_notifier.list_windows_system_sounds()],
            "frozen": bool(getattr(sys, "frozen", False)),
            "formats": {"video": VIDEO_FORMATS, "audio": AUDIO_FORMATS},
            "qualities": {"video": VIDEO_QUALITY_KEYS, "audio": AUDIO_QUALITY_KEYS},
            "filename_tokens": list(FILENAME_TOKENS),
            "tasks": [self._task_dict(t) for t in self._all_tasks()],
            "releases_url": RELEASES_URL,
        }

    def _settings_dict(self) -> dict:
        data = asdict(self._settings)
        data["filename_template"] = outtmpl_to_template(self._settings.filename_template)
        return data

    def save_settings(self, changes: dict) -> dict:
        """Applies the changed settings (unknown keys are ignored) and saves them."""
        known = {f.name: f.type for f in fields(AppSettings)}
        for key, value in (changes or {}).items():
            if key not in known:
                continue
            if key == "filename_template":
                value = template_to_outtmpl(str(value))
            current = getattr(self._settings, key)
            try:
                if isinstance(current, bool):
                    value = bool(value)
                elif isinstance(current, int):
                    value = int(value)
                elif isinstance(current, float):
                    value = float(value)
                elif isinstance(current, list):
                    value = [str(v).strip() for v in value if str(v).strip()] if isinstance(value, list) else \
                        [v.strip() for v in str(value).split(",") if v.strip()]
                else:
                    value = str(value)
            except (TypeError, ValueError):
                continue
            setattr(self._settings, key, value)
        save_settings(self._settings)
        if "language" in (changes or {}) and self._tray is not None:
            self._relabel_tray()
        self._sync_link_server()
        self._queue.resize_workers(max(1, int(self._settings.concurrent_downloads or 1)))
        return {"ok": True, "settings": self._settings_dict()}

    # ------------------------------------------------------------------
    # Analyze and download
    # ------------------------------------------------------------------
    def analyze(self, url: str) -> dict:
        url = (url or "").strip()
        try:
            provider = self._provider(url)
            info = provider.get_info(url)
        except Exception as exc:
            logger.error("Analysis failed: %r", exc)
            return _error_payload(exc)
        if isinstance(info, PlaylistInfo):
            return {"ok": True, "info": _playlist_to_dict(info)}
        data = _video_to_dict(info)
        data["url"] = info.source_url or url
        return {"ok": True, "info": data}

    def parse_links(self, text: str) -> list[str]:
        return parse_urls(text or "")

    def enqueue(self, items: list, options: dict) -> dict:
        """Adds downloads. items: [{"url", "title"?, "thumbnail"?, "platform"?}]."""
        options = options or {}
        media_format = str(options.get("format") or self._settings.default_format).upper()
        if media_format not in VIDEO_FORMATS + AUDIO_FORMATS:
            media_format = "MP4"
        is_video = media_format in VIDEO_FORMATS
        default_quality = self._settings.default_quality_key if is_video else self._settings.default_audio_quality_key
        quality_key = str(options.get("quality") or default_quality)
        audio_bitrate = None
        if not is_video:
            # Same values the old interface passed: "320k" or "best".
            audio_bitrate = "best" if quality_key == "audio_best" else quality_key.replace("audio_", "") + "k"
        trim_start = parse_timestamp(options.get("trim_start"))
        trim_end = parse_timestamp(options.get("trim_end"))
        if trim_start is not None and trim_end is not None and trim_end <= trim_start:
            return {"ok": False, "error_key": "err_trim_range", "error": "Trim end must be after start."}

        ids = []
        for item in items or []:
            url = str((item or {}).get("url") or "").strip()
            if not url:
                continue
            task = DownloadTask(
                url=url,
                media_format=media_format,
                quality_key=quality_key,
                output_dir=Path(self._settings.output_dir).expanduser(),
                audio_bitrate=audio_bitrate,
                filename_template=_literal_outtmpl(item.get("filename")) or self._settings.filename_template,
                embed_thumbnail=self._settings.embed_thumbnail,
                concurrent_fragments=self._settings.concurrent_fragments,
                display_title=str(item.get("title") or url),
                platform=str(item.get("platform") or ""),
                thumbnail_url=item.get("thumbnail") or None,
                cookie_source=self._settings.cookie_source,
                cookie_file_path=self._settings.cookie_file_path or None,
                download_subtitles=bool(options.get("subtitles", self._settings.download_subtitles)),
                subtitle_langs=self._settings.subtitle_langs or None,
                speed_limit_kbps=self._settings.speed_limit_kbps,
                trim_start=trim_start,
                trim_end=trim_end,
                sponsorblock=str(options.get("sponsorblock") or "off"),
                embed_metadata=bool(options.get("metadata", False)),
                tags=item.get("tags") if isinstance(item.get("tags"), dict) else None,
            )
            ids.append(self._queue.enqueue(task))
        return {"ok": True, "ids": ids}

    def pause(self, task_id: str) -> None:
        self._queue.pause(task_id)

    def resume(self, task_id: str) -> None:
        self._queue.resume(task_id)

    def cancel(self, task_id: str) -> None:
        self._queue.cancel(task_id)

    def retry(self, task_id: str) -> dict:
        task = self._queue.get_task(task_id)
        if task is None or task.status not in (TaskStatus.FAILED, TaskStatus.CANCELLED):
            return {"ok": False}
        self._forget(task_id)
        clone = self._clone(task)
        return {"ok": True, "id": self._queue.enqueue(clone)}

    def clear_finished(self) -> None:
        for task in self._all_tasks():
            if task.status in _FINISHED:
                self._forget(task.task_id)
        self._emit("tasks", [self._task_dict(t) for t in self._all_tasks()])

    # ------------------------------------------------------------------
    # History and files
    # ------------------------------------------------------------------
    def history(self) -> list[dict]:
        result = []
        for entry in self._history.list_entries():
            data = asdict(entry)
            data["exists"] = Path(entry.file_path).exists()
            result.append(data)
        return result

    def remove_history(self, entry_id: str) -> None:
        self._history.remove_entry(entry_id)

    def open_file(self, path: str) -> dict:
        return self._safe(lambda: system.open_file(Path(path)))

    def show_file(self, path: str) -> dict:
        return self._safe(lambda: system.show_in_folder(Path(path)))

    def open_output_folder(self) -> dict:
        folder = Path(self._settings.output_dir).expanduser()
        return self._safe(lambda: (folder.mkdir(parents=True, exist_ok=True), system.open_folder(folder)))

    def open_url(self, url: str) -> None:
        """Opens one of the app's own pages (releases, repository) in the browser."""
        if url in (RELEASES_URL, REPO_URL):
            webbrowser.open(url)

    def pick_folder(self) -> Optional[str]:
        import webview

        result = self._window.create_file_dialog(
            webview.FileDialog.FOLDER, directory=self._settings.output_dir or ""
        )
        if not result:
            return None
        folder = result[0] if isinstance(result, (list, tuple)) else result
        self.save_settings({"output_dir": folder})
        return folder

    def pick_sound_file(self, kind: str) -> Optional[str]:
        """kind: "success" or "error". Saves and returns the chosen .wav/.mp3."""
        import webview

        result = self._window.create_file_dialog(
            webview.FileDialog.OPEN, file_types=("Sound files (*.wav;*.mp3)", "All files (*.*)")
        )
        if not result:
            return None
        path = result[0] if isinstance(result, (list, tuple)) else result
        key = "error_sound_path" if kind == "error" else "success_sound_path"
        self.save_settings({key: path})
        return path

    def test_sound(self, kind: str) -> None:
        if kind == "error":
            sound_notifier.play_error(self._settings.error_sound_path or None, self._settings.error_sound_volume)
        else:
            sound_notifier.play_success(self._settings.success_sound_path or None, self._settings.success_sound_volume)

    def pick_cookie_file(self) -> Optional[str]:
        import webview

        result = self._window.create_file_dialog(
            webview.FileDialog.OPEN, file_types=("Cookie files (*.txt)", "All files (*.*)")
        )
        if not result:
            return None
        path = result[0] if isinstance(result, (list, tuple)) else result
        self.save_settings({"cookie_file_path": path, "cookie_source": "file"})
        return path

    # ------------------------------------------------------------------
    # yt-dlp updates
    # ------------------------------------------------------------------
    def check_update(self) -> dict:
        result = update_checker.is_update_available()
        return {
            "installed": result.installed_version,
            "latest": result.latest_version,
            "available": result.update_available,
            "error": result.error,
        }

    def run_update(self) -> dict:
        ok, log = update_checker.run_update()
        if log == "frozen":
            return {"ok": False, "frozen": True}
        return {"ok": ok, "log": log[-2000:]}

    def restart(self) -> None:
        """Starts the app again (after an engine update) and closes this one."""
        args = [sys.executable] + ([] if getattr(sys, "frozen", False) else [sys.argv[0]])
        subprocess.Popen(args, close_fds=True)
        self.quit()

    def quit(self) -> None:
        self._quitting = True
        if self._tray is not None:
            try:
                self._tray.stop()
            except Exception:
                pass
            self._tray = None
        if self._window is not None:
            self._window.destroy()

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------
    def _safe(self, action) -> dict:
        try:
            action()
            return {"ok": True}
        except Exception as exc:
            logger.error("File action failed: %r", exc)
            return {"ok": False, "error": str(exc)}

    def _provider(self, url: str):
        return ProviderRegistry.resolve(
            url,
            cookie_source=self._settings.cookie_source,
            cookie_file_path=self._settings.cookie_file_path or None,
        )

    def _all_tasks(self) -> list[DownloadTask]:
        return self._queue.all_tasks()

    def _forget(self, task_id: str) -> None:
        self._queue.forget(task_id)
        self._last_progress.pop(task_id, None)

    @staticmethod
    def _clone(task: DownloadTask) -> DownloadTask:
        keep = {f.name for f in fields(DownloadTask)} - {
            "task_id", "status", "progress", "result_path", "error", "error_key",
            "error_params", "cancel_event", "pause_event",
        }
        return DownloadTask(**{name: getattr(task, name) for name in keep})

    @staticmethod
    def _task_dict(task: DownloadTask) -> dict:
        progress = task.progress
        return {
            "id": task.task_id,
            "url": task.url,
            "title": task.display_title,
            "thumbnail": task.thumbnail_url,
            "platform": task.platform,
            "format": task.media_format,
            "quality": task.quality_key,
            "status": task.status.value,
            "percent": round(progress.percent, 1) if progress else 0,
            "speed": progress.speed if progress else "",
            "eta": progress.eta if progress else "",
            "stage": progress.status if progress else "",
            "file": str(task.result_path) if task.result_path else None,
            "error_key": task.error_key,
            "error_params": {k: str(v) for k, v in (task.error_params or {}).items()},
            "error": task.error,
            "trim": bool(task.trim_start is not None or task.trim_end is not None),
        }

    def _on_task_update(self, task: DownloadTask) -> None:
        # Runs on worker threads. Progress ticks are throttled; status
        # changes always go through.
        now = time.monotonic()
        is_progress_tick = task.status == TaskStatus.RUNNING and task.progress is not None
        if is_progress_tick:
            last = self._last_progress.get(task.task_id, 0.0)
            stage_done = task.progress.percent >= 100
            if now - last < _PROGRESS_INTERVAL and not stage_done:
                return
        self._last_progress[task.task_id] = now
        self._emit("task", self._task_dict(task))

        if not is_progress_tick and not self._quitting:
            self._persist_queue()
            if self._tray is not None:
                try:
                    self._tray.update_menu()
                except Exception as exc:
                    logger.debug("Tray menu update failed: %r", exc)
        if task.status == TaskStatus.COMPLETED and task.result_path:
            self._on_completed(task)
        elif task.status == TaskStatus.FAILED and self._settings.sound_notifications:
            sound_notifier.play_error(self._settings.error_sound_path or None, self._settings.error_sound_volume)

    def _on_completed(self, task: DownloadTask) -> None:
        if task.tags and task.result_path:
            self._write_song_tags(task)
        try:
            self._history.add_entry(
                HistoryEntry(
                    title=task.display_title or Path(task.result_path).stem,
                    platform=task.platform,
                    file_path=str(task.result_path),
                    thumbnail_url=task.thumbnail_url,
                )
            )
        except OSError as exc:
            logger.error("Could not write history: %r", exc)
        if self._settings.sound_notifications:
            sound_notifier.play_success(self._settings.success_sound_path or None, self._settings.success_sound_volume)
        if self._settings.open_folder_after_download:
            self._safe(lambda: system.show_in_folder(Path(task.result_path)))

    def _write_song_tags(self, task: DownloadTask) -> None:
        """Spotify songs: the song's title, artist, album, year and cover replace the YouTube video's."""
        tags = task.tags or {}
        cover, year = spotify.track_details(str(tags.get("spotify_id") or ""))
        tagger.tag_file(
            Path(task.result_path),
            title=str(tags.get("title") or ""),
            artist=str(tags.get("artist") or ""),
            album=str(tags.get("album") or ""),
            year=year,
            cover=cover,
        )

    def _persist_queue(self) -> None:
        unfinished = [t for t in self._all_tasks() if t.status not in _FINISHED]
        queue_store.save(unfinished)

    def _restore_queue(self) -> None:
        jobs = queue_store.load()
        if not jobs:
            return
        logger.info("Restoring %s unfinished download(s) from the last session", len(jobs))
        for job in jobs:
            try:
                self._queue.enqueue(DownloadTask(**job))
            except TypeError as exc:
                logger.warning("Skipped a saved download that could not be restored: %r", exc)
        self._emit("restored", len(jobs))

    def _clipboard_loop(self) -> None:
        """Watches for new copies while the setting is on.

        Uses the clipboard sequence number rather than the text, so copying
        the same link again (or a link that was already on the clipboard
        when the setting was switched on) is still noticed. What was on the
        clipboard before watching started is ignored.
        """
        if not system.clipboard_supported():
            return
        last_seq: Optional[int] = None
        while not self._quitting:
            time.sleep(_CLIPBOARD_INTERVAL)
            if not self._settings.clipboard_autodetect:
                last_seq = None
                continue
            seq = system.clipboard_sequence()
            if seq is None or seq == last_seq:
                continue
            first_look = last_seq is None
            last_seq = seq
            if first_look:
                continue
            urls = parse_urls(system.read_clipboard_text() or "")
            if urls and ProviderRegistry.is_known_platform(urls[0]):
                self._emit("clipboard", urls[0])

    # ------------------------------------------------------------------
    # Browser extension
    # ------------------------------------------------------------------
    def _sync_link_server(self) -> None:
        if self._settings.browser_extension and not self._quitting:
            self._link_server.start()
        else:
            self._link_server.stop()

    def _bring_forward(self) -> None:
        self._show_from_tray()

    def _on_external_url(self, url: str) -> None:
        """A page sent by the browser extension: bring the window forward and analyze it."""
        logger.info("Link received from the browser extension")
        self._bring_forward()
        self._emit("external", url)

    def _external_download(self, url: str, media_format: str, quality: str, ref: str = "") -> dict:
        """Extension "Download": reads the title, then queues the link without opening the window.
        Lists (playlists, Spotify, pages with several videos) open in the app to pick from."""
        media_format = media_format.upper()
        if media_format not in VIDEO_FORMATS + AUDIO_FORMATS:
            return {"ok": False, "error": "format"}
        allowed = VIDEO_QUALITY_KEYS if media_format in VIDEO_FORMATS else AUDIO_QUALITY_KEYS
        quality = quality if quality in allowed else allowed[0]
        logger.info("Download request from the browser extension (%s)", media_format)

        def work() -> None:
            result = self.analyze(url)
            info = result.get("info") or {}
            if not result.get("ok") or info.get("kind") == "playlist" or info.get("entries"):
                self._on_external_url(url)  # the app shows the list or the real error
                if ref:
                    self._ext_refs[ref] = "opened"
                return
            item = {"url": info.get("url") or url, "title": info.get("title"), "thumbnail": info.get("thumbnail"),
                    "platform": info.get("platform")}
            if info.get("tags"):  # a Spotify song: "Artist - Title" file name and song tags
                item.update(filename=info.get("title"), tags=info.get("tags"))
            queued = self.enqueue([item], {"format": media_format, "quality": quality})
            if ref and queued.get("ids"):
                self._ext_refs[ref] = queued["ids"][0]

        threading.Thread(target=work, name="ExtensionDownload", daemon=True).start()
        return {"ok": True}

    def _external_status(self) -> dict:
        tasks = [self._task_dict(t) for t in self._all_tasks()][-25:]
        keep = ("id", "title", "platform", "format", "status", "percent", "speed", "eta", "file")
        refs = dict(list(self._ext_refs.items())[-50:])
        self._ext_refs = refs
        return {"ok": True, "tasks": [{k: d[k] for k in keep} for d in tasks], "refs": refs}

    def _external_action(self, action: str, task_id: str) -> dict:
        if action == "show":
            self._bring_forward()
            return {"ok": True}
        if action == "folder":
            return self.open_output_folder()
        task = next((t for t in self._all_tasks() if t.task_id == task_id), None)
        if task is None:
            return {"ok": False}
        if action == "cancel":
            self.cancel(task_id)
            return {"ok": True}
        if action in ("open_file", "show_file") and task.result_path:
            return (self.open_file if action == "open_file" else self.show_file)(str(task.result_path))
        return {"ok": False}

    # ------------------------------------------------------------------
    # Window close and tray
    # ------------------------------------------------------------------
    def _tray_available(self) -> bool:
        try:
            import pystray  # noqa: F401
            return True
        except Exception:
            return False

    def _on_closing(self) -> bool:
        """pywebview closing event: returning False keeps the window open."""
        if self._quitting:
            return True
        action = self._settings.close_action if self._tray_available() else "quit"
        if action == "ask":
            # The page shows the question, then calls close_choice(). This handler
            # runs on the window's UI thread, and evaluate_js waits for that same
            # thread, so the message must go from another thread or the app hangs.
            threading.Thread(target=self._emit, args=("close_ask", None), name="CloseAsk", daemon=True).start()
            return False
        if action == "tray":
            self._minimize_to_tray()
            return False
        self._quitting = True
        return True

    def close_choice(self, action: str, always_ask: bool = True) -> None:
        """Answer to the close question: "tray" or "quit"; remembered unless "always ask" stays ticked."""
        action = "tray" if action == "tray" else "quit"
        if not always_ask:
            self.save_settings({"close_action": action})
        if action == "tray" and self._tray_available():
            self._minimize_to_tray()
        else:
            self.quit()

    def _minimize_to_tray(self) -> None:
        if not self._start_tray():
            return  # no tray: keep the window rather than lose the app
        self._window.hide()
        if not self._tray_noticed:
            # Once per run: say where the app went and how to quit it.
            self._tray_noticed = True
            text = I18n(self._settings.language).t("nx_tray_notice")
            threading.Timer(1.0, self._tray_notify, args=(text,)).start()

    def _start_tray(self) -> bool:
        """Shows the tray icon; it stays for as long as the app runs."""
        if self._tray is not None:
            return True
        try:
            import pystray
            from desktop.logo import draw_logo

            image = draw_logo(64)
            t = I18n(self._settings.language).t
            menu = self._tray_menu(pystray, t)
            self._tray = pystray.Icon(APP_NAME, image, APP_NAME, menu)
            threading.Thread(target=self._tray.run, name="Tray", daemon=True).start()
            return True
        except Exception as exc:
            logger.warning("Tray icon could not be shown: %r", exc)
            self._tray = None
            return False

    def _relabel_tray(self) -> None:
        """The tray menu in the newly chosen language."""
        try:
            import pystray

            self._tray.menu = self._tray_menu(pystray, I18n(self._settings.language).t)
            self._tray.update_menu()
        except Exception as exc:
            logger.debug("Tray menu could not be relabelled: %r", exc)

    def _tray_menu(self, pystray, t):
        """Tray icon menu. Texts and ticks are read each time the menu opens."""
        item, separator = pystray.MenuItem, pystray.Menu.SEPARATOR

        def counts() -> tuple[int, int]:
            tasks = self._all_tasks()
            active = sum(1 for x in tasks if x.status in (TaskStatus.RUNNING, TaskStatus.PENDING))
            paused = sum(1 for x in tasks if x.status == TaskStatus.PAUSED)
            return active, paused

        def status_text(_item) -> str:
            active, paused = counts()
            if active:
                return t("nx_tray_active", count=active)
            if paused:
                return t("nx_tray_paused", count=paused)
            return t("nx_tray_idle")

        def toggle(key: str):
            def run(_icon, _item) -> None:
                self.save_settings({key: not getattr(self._settings, key)})
            return run

        return pystray.Menu(
            item(status_text, None, enabled=False),
            separator,
            item(t("nx_tray_show"), lambda: self._show_from_tray(), default=True),
            item(t("nx_tray_paste"), lambda: self._tray_paste()),
            item(t("nx_tray_pause_all"), lambda: self._tray_pause_all(True), visible=lambda _i: counts()[0] > 0),
            item(t("nx_tray_resume_all"), lambda: self._tray_pause_all(False), visible=lambda _i: counts()[1] > 0),
            item(t("nx_tray_folder"), lambda: self.open_output_folder()),
            separator,
            item(t("nx_menu_archive"), lambda: self._tray_navigate("archive")),
            item(t("nx_menu_settings"), lambda: self._tray_navigate("settings")),
            separator,
            item(t("nx_tray_sounds"), toggle("sound_notifications"), checked=lambda _i: self._settings.sound_notifications),
            item(t("nx_tray_clipboard"), toggle("clipboard_autodetect"), checked=lambda _i: self._settings.clipboard_autodetect),
            separator,
            item(t("nx_tray_quit"), lambda: self.quit()),
        )

    def _tray_navigate(self, view: str) -> None:
        self._show_from_tray()
        self._emit("navigate", view)

    def _tray_paste(self) -> None:
        """Tray "Download link from clipboard": shows the window and analyzes the copied link."""
        urls = parse_urls(system.read_clipboard_text() or "")
        if not urls:
            self._tray_notify(I18n(self._settings.language).t("nx_tray_no_link"))
            return
        self._show_from_tray()
        self._emit("external", urls[0])

    def _tray_pause_all(self, pause: bool) -> None:
        for task in self._all_tasks():
            if pause and task.status in (TaskStatus.RUNNING, TaskStatus.PENDING):
                self.pause(task.task_id)
            elif not pause and task.status == TaskStatus.PAUSED:
                self.resume(task.task_id)

    def _tray_notify(self, message: str) -> None:
        try:
            if self._tray is not None:
                self._tray.notify(message, APP_NAME)
        except Exception as exc:
            logger.debug("Tray notification failed: %r", exc)

    def _show_from_tray(self) -> None:
        """Brings the window back (tray icon, menu or an extension link)."""
        if self._window is None:
            return
        try:
            self._window.show()
            self._window.restore()
        except Exception as exc:
            logger.debug("Could not bring the window forward: %r", exc)

    def _shutdown(self) -> None:
        self._quitting = True
        if self._tray is not None:
            try:
                self._tray.stop()  # otherwise a dead icon stays in the tray
            except Exception:
                pass
            self._tray = None
        self._link_server.stop()
        self._persist_queue()
        self._queue.shutdown()


class _ExtensionAdapter:
    """What desktop/link_server.py may call. Kept apart from Api so these
    methods are not exposed to the page's JavaScript."""

    def __init__(self, api: Api) -> None:
        self._api = api

    def ext_open(self, url: str) -> None:
        self._api._on_external_url(url)

    def ext_download(self, url: str, media_format: str, quality: str, ref: str = "") -> dict:
        return self._api._external_download(url, media_format, quality, ref)

    def ext_status(self) -> dict:
        return self._api._external_status()

    def ext_action(self, action: str, task_id: str) -> dict:
        return self._api._external_action(action, task_id)

