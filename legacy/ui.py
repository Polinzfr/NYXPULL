"""CustomTkinter-based media downloader UI."""

from __future__ import annotations

import logging
import threading
import time
from pathlib import Path
from tkinter import filedialog
from typing import Callable, Optional

import customtkinter as ctk
from PIL import Image

from core.config import AppSettings, load_settings, save_settings
from core.providers import ProviderRegistry
from core.task_queue import DownloadTask, TaskQueueManager, TaskStatus
from core.downloader import (
    DownloadError,
    FFmpegNotFoundError,
    InvalidURLError,
    NetworkError,
    PlaylistInfo,
    ProgressInfo,
    VideoInfo,
    format_count,
    format_duration_display,
    format_upload_date,
    load_thumbnail,
)
from core.i18n import AUDIO_FORMATS, I18n, VIDEO_FORMATS
from legacy.settings_dialog import SettingsDialog, open_folder_in_explorer
from core.history_manager import HistoryEntry, HistoryManager
from legacy.history_dialog import HistoryDialog
from legacy.batch_dialog import BatchDialog
from core import update_checker
from core import sound_notifier
logger = logging.getLogger(__name__)

try:
    from tkinterdnd2 import DND_TEXT, TkinterDnD

    _DND_AVAILABLE = True
except ImportError as exc:
    _DND_AVAILABLE = False
    logger.info("Drag-and-drop support unavailable (tkinterdnd2 not installed, harmless): %r", exc)

try:
    import pystray
    from PIL import ImageDraw

    _TRAY_AVAILABLE = True
except ImportError as exc:
    _TRAY_AVAILABLE = False
    logger.info("System tray support unavailable (pystray not installed, harmless): %r", exc)

# customtkinter's CTk is already a tkinter.Tk subclass; combining it DIRECTLY with tkinterdnd2's
# own TkinterDnD.Tk through multiple inheritance causes an MRO conflict. The known workaround is
# to use only the DnDWrapper mixin, which provides the drag-and-drop methods
# (drop_target_register, dnd_bind, etc.). It is not a real Tk subclass; calling
# TkinterDnD._require(self) in __init__ adds drag-and-drop support ON TOP of CTk. If tkinterdnd2
# isn't installed, the app keeps working normally without drag and drop.
_APP_BASE_CLASSES = (ctk.CTk, TkinterDnD.DnDWrapper) if _DND_AVAILABLE else (ctk.CTk,)


def _build_tray_icon_image() -> "Image.Image":
    """Generates a simple single-file tray icon (so we don't depend on an external .ico/.png asset)
    - a download arrow on a blue background.
    """
    size = 64
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    draw.ellipse((2, 2, size - 2, size - 2), fill=(31, 83, 141, 255))
    draw.polygon(
        [(20, 18), (44, 18), (44, 34), (52, 34), (32, 52), (12, 34), (20, 34)],
        fill=(255, 255, 255, 255),
    )
    return img


class MediaDownloaderApp(*_APP_BASE_CLASSES):
    """Main window of the media download/conversion application."""

    def __init__(self) -> None:
        super().__init__()

        if _DND_AVAILABLE:
            self.TkdndVersion = TkinterDnD._require(self)

        self.settings = load_settings()
        self.i18n = I18n(self.settings.language)

        ctk.set_appearance_mode(self.settings.theme)
        # IMPORTANT LIMIT: set_default_color_theme() only takes effect HERE,
        # before the first widgets are created — changing it later (from
        # Settings) does NOT update existing widgets (a known CTk
        # limitation). That's why settings_dialog.py shows a "restart"
        # notice when the color theme changes; there's no live-apply
        # mechanism here.
        ctk.set_default_color_theme(self.settings.color_theme)

        self._output_dir = Path(self.settings.output_dir)
        self._current_url = ""
        self._video_info: Optional[VideoInfo] = None
        self._thumbnail_ref: Optional[ctk.CTkImage] = None
        self._empty_thumbnail: Optional[ctk.CTkImage] = None
        self._is_busy = False
        self._settings_window: Optional[SettingsDialog] = None
        self._history_manager = HistoryManager()
        self._history_window: Optional[HistoryDialog] = None

        # --- Playlist support state ---
        self._playlist_info: Optional[PlaylistInfo] = None
        self._selected_indices: set[int] = set()
        self._entry_vars: dict[int, ctk.BooleanVar] = {}
        self._base_geometry = "820x780"
        self._playlist_geometry = "1180x780"

        # --- Playlist row thumbnails (lazy-load) and click-to-preview state ---
        self._playlist_load_token = 0
        self._entry_thumb_labels: dict[int, ctk.CTkLabel] = {}
        self._entry_thumb_images: dict[int, Image.Image] = {}
        self._entry_thumb_refs: dict[int, ctk.CTkImage] = {}
        self._selected_preview_index: Optional[int] = None
        self._entry_detail_token = 0

        # --- Download Queue (Producer-Consumer) ---
        # _on_download / _on_download_playlist no longer call
        # download_media() directly; they build a DownloadTask per video and
        # enqueue() it. Progress/completion notifications flow through
        # _on_task_update (and from there to _handle_single_task_update /
        # _handle_playlist_task_update).
        self._active_tasks: dict[str, DownloadTask] = {}
        self._single_task_id: Optional[str] = None
        self._playlist_batch: Optional[dict] = None
        # STRICT DOUBLE-NOTIFICATION LOCK: once a task_id's COMPLETED/FAILED
        # notification (popup + folder-open) has been processed, its id
        # goes here. _handle_single_task_update unconditionally ignores any
        # further call for the same task_id (regardless of cause — a
        # delayed after(0) callback, a possible double-notify, etc).
        self._notified_task_ids: set[str] = set()
        self._last_status_text: Optional[str] = None
        self._last_status_update_time: float = 0.0

        # --- Download panel (Dashboard) — per-row live tracking ---
        # The data/widget split is deliberate: _playlist_row_data is a cheap
        # dict (can be updated at high frequency), _playlist_row_widgets are
        # the actual CTk widgets (expensive, created LAZILY, synced at a
        # fixed cadence). Detailed rationale in _sync_dashboard_rows.
        self._playlist_row_data: dict[str, dict] = {}
        self._playlist_row_widgets: dict[str, dict] = {}
        self._dirty_row_ids: set[str] = set()
        self._dashboard_sync_job: Optional[str] = None
        # NOTE (fitting the screen): 1040 used to overflow below the
        # taskbar on standard 1080p screens; reduced to 850. Since
        # CTkScrollableFrame already scrolls internally, a growing row
        # count doesn't overflow the panel — it just becomes scrollable
        # within itself.
        self._dashboard_geometry = "820x850"
        # The currently-running after() job for the animation that resizes
        # window width/height gradually rather than instantly — see
        # _smooth_resize. Both the playlist analysis panel's open/close and
        # the download Dashboard's open/close use this.
        self._resize_animation_job: Optional[str] = None

        # --- Custom background image (only visible in margins/edges; all
        # existing panels stay opaque, see _apply_background_image) ---
        self._background_image_source: Optional[Image.Image] = None  # PIL, raw/original
        self._background_ctk_image: Optional[ctk.CTkImage] = None  # last rendered
        self._background_resize_job: Optional[str] = None

        # --- Clipboard Auto-Detect ---
        # See _check_clipboard_for_autofill. While the toggle is on, links
        # copied to the clipboard that ProviderRegistry.is_known_platform()
        # confirms belong to a KNOWN platform (YouTube/TikTok/Instagram/
        # Twitter) are auto-filled and Analyze is triggered (regardless of
        # whether the box is empty/full — see the note in
        # _check_clipboard_for_autofill). _last_seen_clipboard prevents
        # re-filling/re-analyzing the same link every 800ms while it stays
        # on the clipboard (won't re-trigger until the user copies
        # something different).
        self._clipboard_check_job: Optional[str] = None
        self._last_seen_clipboard: str = ""

        # --- Sistem tepsisi (tray) ---
        self._tray_icon: Optional["pystray.Icon"] = None
        self._tray_thread: Optional[threading.Thread] = None

        self._task_queue_manager = TaskQueueManager(
            on_task_update=self._on_task_update,
            dispatch_to_main_thread=lambda fn: self.after(0, fn),
            max_workers=self.settings.concurrent_downloads,
        )
        self._task_queue_manager.start()

        self._build_ui()
        self._apply_settings_to_ui()
        self._refresh_texts()

        # Start the Clipboard Auto-Detect loop ONCE; each turn it checks the
        # toggle's current state and reschedules itself (see
        # _check_clipboard_for_autofill) — it keeps quietly running even
        # while the toggle is off, it just does nothing. Deliberate choice
        # to avoid building a separate start/stop state machine.
        self._clipboard_check_job = self.after(800, self._check_clipboard_for_autofill)

        # Ensures worker threads (even daemon ones) get a clean shutdown
        # signal when the window closes.
        self.protocol("WM_DELETE_WINDOW", self._on_close)

        # Drag and drop: a link can be dropped ANYWHERE on the window. FIX: this used to
        # be bound only to url_entry (a CTkEntry, which is a composite widget) and never
        # triggered on some machines. customtkinter widgets are mostly built on top of a
        # Canvas/Frame, so tkinterdnd2's OLE drag&drop registration doesn't work reliably
        # on such composite widgets on some Windows setups. Instead we register on the
        # root window (self) - Tk child widgets (non-Toplevel) share the same native
        # window (HWND), so a drop is caught wherever it lands. If tkinterdnd2 isn't
        # installed this step is skipped - drag and drop isn't required for the app to
        # work.
        if _DND_AVAILABLE:
            self.drop_target_register(DND_TEXT)
            self.dnd_bind("<<Drop>>", self._on_url_drop)

        # yt-dlp update check: deliberately delayed a bit after startup
        # (after(1500,...), so it doesn't block the UI's first paint), runs
        # on a background thread — the network request (PyPI) must NEVER
        # block the UI.
        self.after(1500, self._check_for_yt_dlp_update)

    def _check_for_yt_dlp_update(self) -> None:
        def worker() -> None:
            result = update_checker.is_update_available()
            self.after(0, lambda: self._on_update_check_result(result))

        threading.Thread(target=worker, daemon=True).start()

    def _on_update_check_result(self, result: update_checker.UpdateCheckResult) -> None:
        if result.update_available:
            self.update_btn.configure(text=f"{self.i18n.t('update_available')} ({result.latest_version})")
            self.update_btn.grid()
        # If result.error is set (network issue etc.), we show nothing —
        # no need to greet the user with a warning on startup.

    def _on_update_yt_dlp_clicked(self) -> None:
        self.update_btn.configure(state="disabled", text=self.i18n.t("update_updating"))

        def worker() -> None:
            success, log = update_checker.run_update()
            self.after(0, lambda: self._on_update_finished(success, log))

        threading.Thread(target=worker, daemon=True).start()

    def _on_update_finished(self, success: bool, log: str) -> None:
        t = self.i18n.t
        if success:
            self.update_btn.grid_remove()
            self._show_notification_dialog(
                t("update_complete_title"),
                t("update_complete_message"),
                is_error=False,
            )
        else:
            self.update_btn.configure(state="normal", text=t("update_available"))
            self._show_notification_dialog(
                t("update_failed_title"),
                t("update_failed_message", log=log[-500:] if log else "(no details)"),
                is_error=True,
            )

    def _open_batch_dialog(self) -> None:
        BatchDialog(parent=self, i18n=self.i18n, on_urls_submitted=self._on_batch_urls_submitted)

    def _on_url_drop(self, event) -> None:
        """Handles link(s) dropped onto the URL box via drag and drop.

        FIX: when dragging a link, browsers usually send not ONLY the URL but also the page title
        on a separate line after it (e.g. "https://...\\r\\nVideo Title\\r\\n"). The old code split
        on ALL whitespace with .split() - so every word of the title was mistaken for a separate
        "URL" and garbage data reached Analyze. Now we split line by line and only lines that
        ACTUALLY start with http(s) count as URLs; other lines, such as the title, are silently
        discarded.
        """
        if self._is_busy:
            return
        raw = event.data or ""
        lines = [line.strip().strip("{}").strip() for line in raw.replace("\r", "\n").split("\n")]
        urls = [line for line in lines if line.lower().startswith(("http://", "https://"))]
        if not urls:
            return
        if len(urls) == 1:
            self.url_entry.delete(0, "end")
            self.url_entry.insert(0, urls[0])
            self._on_analyze()
        else:
            self._on_batch_urls_submitted(urls)

    def _on_batch_urls_submitted(self, urls: list[str]) -> None:
        """Enqueues the URL list from BatchDialog, reusing the existing
        playlist-batch mechanism (see _handle_playlist_task_update/
        _finish_playlist_batch). Each URL becomes an independent
        DownloadTask using the main window's CURRENT format/quality/output-
        folder selection — the SAME kwargs logic as _on_download, not
        duplicated in a second place (see batch_dialog.py's docstring).
        """
        if self._is_busy:
            return  # busy-lock: don't enter if a single/playlist/other batch is already running

        media_format = self.format_menu.get()
        selected_quality = self.quality_menu.get()
        quality_key = self.i18n.quality_key_from_label(selected_quality)
        if media_format in AUDIO_FORMATS:
            audio_bitrate = self._resolve_audio_bitrate(media_format, selected_quality)
        else:
            audio_bitrate = self._resolve_audio_bitrate(media_format, self.audio_quality_menu.get())

        self._single_task_id = None
        self._playlist_batch = {
            "total": len(urls),
            "task_ids": set(),
            "completed": 0,
            "failed": [],
            "cancelled": 0,
            "label": self.i18n.t("batch_label_bulk"),
            "finished_notified": False,
            "processed_ids": set(),
        }

        self._set_busy(True)
        for url in urls:
            task = DownloadTask(
                url=url,
                media_format=media_format,
                quality_key=quality_key,
                output_dir=self._output_dir,
                audio_bitrate=audio_bitrate,
                filename_template=self.settings.filename_template,
                embed_thumbnail=self.settings.embed_thumbnail,
                concurrent_fragments=self.settings.concurrent_fragments,
                status_messages=self._status_messages(),
                display_title=url,  # no analysis step — video info isn't known yet
                cookie_source=self.settings.cookie_source,
                cookie_file_path=self.settings.cookie_file_path or None,
                download_subtitles=getattr(self.settings, "download_subtitles", False),
                subtitle_langs=getattr(self.settings, "subtitle_langs", None),
                speed_limit_kbps=getattr(self.settings, "speed_limit_kbps", 0),
            )
            self._playlist_batch["task_ids"].add(task.task_id)
            self._task_queue_manager.enqueue(task)

    def _on_close(self) -> None:
        if _TRAY_AVAILABLE and getattr(self.settings, "minimize_to_tray", True):
            try:
                self._minimize_to_tray()
                return
            except Exception as exc:
                logger.warning("Minimizing to the system tray failed, falling back to a normal close: %r", exc)
        self._shutdown_and_destroy()

    def _shutdown_and_destroy(self) -> None:
        if self._tray_icon is not None:
            self._tray_icon.stop()
            self._tray_icon = None
        if self._dashboard_sync_job is not None:
            self.after_cancel(self._dashboard_sync_job)
            self._dashboard_sync_job = None
        if self._resize_animation_job is not None:
            self.after_cancel(self._resize_animation_job)
            self._resize_animation_job = None
        if self._background_resize_job is not None:
            self.after_cancel(self._background_resize_job)
            self._background_resize_job = None
        if self._clipboard_check_job is not None:
            self.after_cancel(self._clipboard_check_job)
            self._clipboard_check_job = None
        self._task_queue_manager.shutdown()
        sound_notifier.stop()  # a sound tested from the Settings window might still be playing
        self.destroy()

    def _minimize_to_tray(self) -> None:
        """Hides the window and starts an icon in the system tray.

        pystray.Icon.run() is a blocking call, so it runs in a separate daemon thread - it never
        blocks the Tkinter mainloop. Callbacks from the tray menu (which run in pystray's own
        thread) are dispatched to the main thread with self.after(0, ...), the same pattern
        task_queue.py uses for UI updates.
        """
        self.withdraw()
        if self._tray_icon is not None:
            return  # already running
        image = _build_tray_icon_image()
        menu = pystray.Menu(
            pystray.MenuItem(self.i18n.t("tray_show"), self._on_tray_show, default=True),
            pystray.MenuItem(self.i18n.t("tray_exit"), self._on_tray_quit),
        )
        self._tray_icon = pystray.Icon("medya_indirici", image, self.i18n.t("app_title"), menu)
        self._tray_thread = threading.Thread(target=self._tray_icon.run, daemon=True)
        self._tray_thread.start()

    def _on_tray_show(self, icon, item) -> None:
        self.after(0, self._restore_from_tray)

    def _restore_from_tray(self) -> None:
        if self._tray_icon is not None:
            self._tray_icon.stop()
            self._tray_icon = None
        self.deiconify()
        self.lift()
        self.focus_force()

    def _on_tray_quit(self, icon, item) -> None:
        self.after(0, self._handle_tray_quit_request)

    def _handle_tray_quit_request(self) -> None:
        """Called when 'Quit' is chosen from the tray menu - if a download is active (a single one
        or an unfinished playlist batch) it does NOT close the app without asking the user to
        confirm, so that a half-finished download isn't cancelled silently.
        """
        batch_active = bool(self._playlist_batch) and not self._playlist_batch.get("finished_notified", False)
        has_active_download = self._single_task_id is not None or batch_active

        if has_active_download:
            self._restore_from_tray()
            if not self._confirm_dialog(self.i18n.t("app_title"), self.i18n.t("tray_quit_confirm_message")):
                return

        self._shutdown_and_destroy()

    def _confirm_dialog(self, title: str, message: str) -> bool:
        """A simple Yes/No confirmation window - the same visual language as
        _show_notification_dialog, but with two choices instead of a single OK button.
        """
        dialog = ctk.CTkToplevel(self)
        dialog.title(title)
        dialog.transient(self)
        dialog.grab_set()
        dialog.geometry("420x220")
        dialog.grid_columnconfigure(0, weight=1)
        dialog.grid_columnconfigure(1, weight=1)
        dialog.grid_rowconfigure(0, weight=1)

        ctk.CTkLabel(dialog, text=message, wraplength=380, justify="left").grid(
            row=0, column=0, columnspan=2, padx=20, pady=(20, 12), sticky="nsew"
        )

        result = {"value": False}

        def on_yes() -> None:
            result["value"] = True
            dialog.destroy()

        def on_no() -> None:
            result["value"] = False
            dialog.destroy()

        ctk.CTkButton(dialog, text=self.i18n.t("ok"), command=on_yes).grid(
            row=1, column=0, padx=(20, 8), pady=(0, 20), sticky="ew"
        )
        ctk.CTkButton(
            dialog, text=self.i18n.t("cancel"), fg_color="transparent", border_width=1, command=on_no
        ).grid(row=1, column=1, padx=(8, 20), pady=(0, 20), sticky="ew")

        dialog.update_idletasks()
        x = self.winfo_x() + (self.winfo_width() - dialog.winfo_width()) // 2
        y = self.winfo_y() + (self.winfo_height() - dialog.winfo_height()) // 2
        dialog.geometry(f"+{x}+{y}")

        self.wait_window(dialog)
        return result["value"]

    def _on_task_update(self, task: DownloadTask) -> None:
        """Handles status updates from TaskQueueManager (runs on the main thread).

        Routes the task to the right handler depending on whether it
        belongs to the currently-tracked playlist batch or a single
        download. If it belongs to neither (e.g. a delayed update arriving
        after the user switched screens), it's silently ignored — the UI
        state no longer cares about it.
        """
        self._active_tasks[task.task_id] = task

        if self._playlist_batch and task.task_id in self._playlist_batch["task_ids"]:
            self._handle_playlist_task_update(task)
            return

        if self._single_task_id is not None and task.task_id == self._single_task_id:
            self._handle_single_task_update(task)
            return

    def _on_cancel_single(self) -> None:
        if self._single_task_id:
            self._task_queue_manager.cancel(self._single_task_id)

    def _on_toggle_pause_single(self) -> None:
        if not self._single_task_id:
            return
        task = self._task_queue_manager.get_task(self._single_task_id)
        if task is None:
            return
        if task.status == TaskStatus.PAUSED:
            self._task_queue_manager.resume(self._single_task_id)
        elif task.status == TaskStatus.RUNNING:
            self._task_queue_manager.pause(self._single_task_id)

    def _build_ui(self) -> None:
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(2, weight=1)

        # IMPORTANT (ordering): this label is created FIRST (i.e. lowest in
        # the stacking order) using `place()` to cover the ENTIRE window.
        # Every other widget is added with `grid()` on the same `self` —
        # place and grid can coexist on the same parent. Since all panels
        # are OPAQUE, the image only shows in margins/edges, never behind
        # widgets — a deliberate choice for readability.
        self.background_label = ctk.CTkLabel(self, text="", image=None)
        self.background_label.place(relx=0, rely=0, relwidth=1, relheight=1)
        self._apply_background_image(self.settings.background_image_path)
        self.bind("<Configure>", self._on_window_configure)

        top_bar = ctk.CTkFrame(self, fg_color="transparent")
        top_bar.grid(row=0, column=0, sticky="ew", padx=24, pady=(15, 5))
        top_bar.grid_columnconfigure(0, weight=1)

        self.header_label = ctk.CTkLabel(
            top_bar,
            text="",
            font=ctk.CTkFont(family="Segoe UI", size=24, weight="bold"),
            anchor="w",
        )
        self.header_label.grid(row=0, column=0, sticky="w", pady=(0, 2))

        self.update_btn = ctk.CTkButton(
            top_bar,
            text=self.i18n.t("update_available"),
            height=36,
            fg_color="#B8860B",
            hover_color="#8B6508",
            command=self._on_update_yt_dlp_clicked,
        )
        self.update_btn.grid(row=0, column=1, sticky="e", padx=(10, 0))
        self.update_btn.grid_remove()  # hidden until an update is detected

        self.batch_btn = ctk.CTkButton(
            top_bar,
            text="📋",
            width=40,
            height=36,
            font=ctk.CTkFont(size=18),
            command=self._open_batch_dialog,
        )
        self.batch_btn.grid(row=0, column=2, sticky="e", padx=(10, 0))

        self.history_btn = ctk.CTkButton(
            top_bar,
            text="📜",
            width=40,
            height=36,
            font=ctk.CTkFont(size=18),
            command=self._open_history,
        )
        self.history_btn.grid(row=0, column=3, sticky="e", padx=(10, 0))

        self.settings_btn = ctk.CTkButton(
            top_bar,
            text="⚙",
            width=40,
            height=36,
            font=ctk.CTkFont(size=18),
            command=self._open_settings,
        )
        self.settings_btn.grid(row=0, column=4, sticky="e", padx=(10, 0))

        self.subtitle_label = ctk.CTkLabel(
            top_bar,
            text="",
            font=ctk.CTkFont(size=13),
            text_color=("gray40", "gray60"),
            anchor="w",
        )
        self.subtitle_label.grid(row=1, column=0, columnspan=5, sticky="w", pady=(2, 10))

        url_frame = ctk.CTkFrame(self)
        url_frame.grid(row=1, column=0, padx=24, pady=16, sticky="ew")
        url_frame.grid_columnconfigure(0, weight=1)

        self.url_entry = ctk.CTkEntry(
            url_frame,
            placeholder_text="",
            height=42,
            font=ctk.CTkFont(size=14),
        )
        self.url_entry.grid(row=0, column=0, padx=(16, 8), pady=16, sticky="ew")

        self.analyze_btn = ctk.CTkButton(
            url_frame,
            text="",
            width=120,
            height=42,
            command=self._on_analyze,
        )
        self.analyze_btn.grid(row=0, column=1, padx=(0, 16), pady=16)

        # Clipboard Auto-Detect toggle — see _clipboard_check_job and
        # _check_clipboard_for_autofill in __init__.
        self.clipboard_autodetect_var = ctk.BooleanVar(value=False)
        self.clipboard_autodetect_switch = ctk.CTkSwitch(
            url_frame,
            text=self.i18n.t("clipboard_autodetect_label"),
            variable=self.clipboard_autodetect_var,
            onvalue=True,
            offvalue=False,
            command=self._on_clipboard_autodetect_toggle,
        )
        self.clipboard_autodetect_switch.grid(row=0, column=2, padx=(0, 16), pady=16)

        info_frame = ctk.CTkFrame(self)
        info_frame.grid(row=2, column=0, padx=24, pady=(0, 12), sticky="nsew")
        info_frame.grid_columnconfigure(1, weight=1)
        info_frame.grid_columnconfigure(2, weight=1)

        self.thumbnail_label = ctk.CTkLabel(
            info_frame,
            text="",
            width=240,
            height=135,
            fg_color=("gray85", "gray25"),
            corner_radius=8,
        )
        self.thumbnail_label.grid(row=0, column=0, rowspan=2, padx=16, pady=16, sticky="nw")

        meta_frame = ctk.CTkFrame(info_frame, fg_color="transparent")
        meta_frame.grid(row=0, column=1, padx=(0, 16), pady=(16, 8), sticky="nsew")
        meta_frame.grid_columnconfigure(0, weight=1)

        self.title_label = ctk.CTkLabel(
            meta_frame,
            text="",
            font=ctk.CTkFont(size=15, weight="bold"),
            anchor="w",
            wraplength=400,
            justify="left",
        )
        self.title_label.grid(row=0, column=0, sticky="ew", pady=(0, 6))

        self.meta_labels: dict[str, ctk.CTkLabel] = {}
        meta_keys = ("platform", "channel", "duration", "upload_date", "views", "likes", "dislikes")
        for idx, key in enumerate(meta_keys, start=1):
            label = ctk.CTkLabel(
                meta_frame,
                text="",
                font=ctk.CTkFont(size=13),
                anchor="w",
                text_color=("gray30", "gray70"),
            )
            label.grid(row=idx, column=0, sticky="w", pady=2)
            self.meta_labels[key] = label

        # --- Playlist panel (checkbox list) ---
        # Only shown with grid() once a playlist has been analyzed; stays
        # hidden with grid_remove() for the single-video flow, doesn't
        # disturb the page layout.
        self.playlist_panel = ctk.CTkFrame(info_frame, fg_color="transparent")
        self.playlist_panel.grid_columnconfigure(0, weight=1)
        self.playlist_panel.grid_rowconfigure(2, weight=1)

        self.playlist_header_label = ctk.CTkLabel(
            self.playlist_panel,
            text="",
            font=ctk.CTkFont(size=13, weight="bold"),
            anchor="w",
            wraplength=260,
            justify="left",
        )
        self.playlist_header_label.grid(row=0, column=0, sticky="w", pady=(16, 4))

        self.playlist_select_btn = ctk.CTkButton(
            self.playlist_panel,
            text="",
            width=150,
            command=self._on_toggle_select_all,
        )
        self.playlist_select_btn.grid(row=1, column=0, sticky="w", pady=(0, 8))

        self.playlist_scroll = ctk.CTkScrollableFrame(
            self.playlist_panel,
            width=260,
            height=220,
        )
        self.playlist_scroll.grid(row=2, column=0, sticky="nsew", pady=(0, 16))
        self.playlist_scroll.grid_columnconfigure(0, weight=1)

        options_frame = ctk.CTkFrame(self)
        options_frame.grid(row=3, column=0, padx=24, pady=8, sticky="ew")
        options_frame.grid_columnconfigure((0, 1, 2, 3), weight=1)

        self.format_header = ctk.CTkLabel(options_frame, text="")
        self.format_header.grid(row=0, column=0, padx=8, pady=(12, 4))
        
        self.audio_quality_header = ctk.CTkLabel(options_frame, text=self.i18n.t("audio_quality_header"))
        self.audio_quality_header.grid(row=0, column=1, padx=8, pady=(12, 4))
        
        self.quality_header = ctk.CTkLabel(options_frame, text="")
        self.quality_header.grid(row=0, column=2, padx=8, pady=(12, 4))
        
        self.folder_header = ctk.CTkLabel(options_frame, text="")
        self.folder_header.grid(row=0, column=3, padx=8, pady=(12, 4))

        self.format_menu = ctk.CTkOptionMenu(
            options_frame,
            values=VIDEO_FORMATS + AUDIO_FORMATS,
            command=self._on_format_change,
        )
        self.format_menu.grid(row=1, column=0, padx=8, pady=(0, 16), sticky="ew")

        self.audio_quality_menu = ctk.CTkOptionMenu(
            options_frame,
            values=self._video_audio_bitrate_options(),
        )
        self.audio_quality_menu.grid(row=1, column=1, padx=8, pady=(0, 16), sticky="ew")
        self.audio_quality_menu.set(self.i18n.t("quality_best"))

        self.quality_menu = ctk.CTkOptionMenu(
            options_frame,
            values=self.i18n.video_quality_options(),
        )
        self.quality_menu.grid(row=1, column=2, padx=8, pady=(0, 16), sticky="ew")

        folder_frame = ctk.CTkFrame(options_frame, fg_color="transparent")
        folder_frame.grid(row=1, column=3, padx=8, pady=(0, 16), sticky="ew")
        folder_frame.grid_columnconfigure(0, weight=1)

        self.folder_label = ctk.CTkLabel(
            folder_frame,
            text=self._truncate_path(str(self._output_dir)),
            anchor="w",
            font=ctk.CTkFont(size=12),
        )
        self.folder_label.grid(row=0, column=0, sticky="ew", padx=(0, 8))

        self.folder_btn = ctk.CTkButton(
            folder_frame,
            text="",
            width=70,
            command=self._on_select_folder,
        )
        self.folder_btn.grid(row=0, column=1)

        self.download_btn = ctk.CTkButton(
            self,
            text="",
            height=44,
            font=ctk.CTkFont(size=15, weight="bold"),
            command=self._on_download,
        )
        self.download_btn.grid(row=4, column=0, padx=24, pady=8, sticky="ew")

        self.progress_frame = ctk.CTkFrame(self)
        self.progress_frame.grid(row=5, column=0, padx=24, pady=(8, 20), sticky="ew")
        self.progress_frame.grid_columnconfigure(0, weight=1)

        self.status_label = ctk.CTkLabel(
            self.progress_frame,
            text="",
            font=ctk.CTkFont(size=13),
            anchor="w",
        )
        self.status_label.grid(row=0, column=0, padx=16, pady=(12, 4), sticky="ew")

        # Cancel / Pause-Resume buttons - only meaningful while a download is active, so
        # they are hidden by default (_set_busy shows/hides them).
        control_frame = ctk.CTkFrame(self.progress_frame, fg_color="transparent")
        control_frame.grid(row=0, column=1, padx=(0, 16), pady=(12, 4), sticky="e")

        self.pause_btn = ctk.CTkButton(
            control_frame,
            text="⏸️",
            width=32,
            height=24,
            font=ctk.CTkFont(size=12),
            command=self._on_toggle_pause_single,
        )
        self.pause_btn.grid(row=0, column=0, padx=(0, 4))

        self.cancel_btn = ctk.CTkButton(
            control_frame,
            text="❌",
            width=32,
            height=24,
            font=ctk.CTkFont(size=12),
            fg_color="transparent",
            border_width=1,
            command=self._on_cancel_single,
        )
        self.cancel_btn.grid(row=0, column=1)
        control_frame.grid_remove()
        self._single_control_frame = control_frame

        self.progress_bar = ctk.CTkProgressBar(self.progress_frame)
        self.progress_bar.grid(row=1, column=0, padx=16, pady=4, sticky="ew")
        self.progress_bar.set(0)

        stats_frame = ctk.CTkFrame(self.progress_frame, fg_color="transparent")
        stats_frame.grid(row=2, column=0, padx=16, pady=(4, 12), sticky="ew")
        stats_frame.grid_columnconfigure((0, 1), weight=1)

        self.speed_label = ctk.CTkLabel(
            stats_frame,
            text="",
            font=ctk.CTkFont(size=12),
            anchor="w",
        )
        self.speed_label.grid(row=0, column=0, sticky="w")

        self.eta_label = ctk.CTkLabel(
            stats_frame,
            text="",
            font=ctk.CTkFont(size=12),
            anchor="e",
        )
        self.eta_label.grid(row=0, column=1, sticky="e")

        # --- Download panel (Dashboard) ---
        # The macro summary (status_label/progress_bar above) is shown
        # alongside the micro per-row detail (this panel). Fully hidden
        # with grid_remove() before a playlist download starts; the window
        # doesn't reserve space for it.
        self.dashboard_frame = ctk.CTkScrollableFrame(self, height=220)
        self.dashboard_frame.grid(row=6, column=0, padx=24, pady=(0, 16), sticky="nsew")
        self.dashboard_frame.grid_columnconfigure(0, weight=1)
        self.dashboard_frame.grid_remove()

        self.geometry(self._base_geometry)
        self.minsize(720, 700)

    def _apply_settings_to_ui(self) -> None:
        self._output_dir = Path(self.settings.output_dir)
        self.folder_label.configure(text=self._truncate_path(str(self._output_dir)))
        self.format_menu.set(self.settings.default_format)
        self._on_format_change(self.settings.default_format)
        self.quality_menu.set(
            self.i18n.quality_label_from_key(self.settings.default_quality_key)
        )
        self.clipboard_autodetect_var.set(self.settings.clipboard_autodetect)

    def _on_clipboard_autodetect_toggle(self) -> None:
        """Called when the Clipboard Auto-Detect switch changes.

        NOTE: this is the first place in ui.py that calls save_settings()
        DIRECTLY — until now, persistent settings were only written from
        settings_dialog.py's "Save" flow. Deliberate choice: this is a
        toggle switch, not a form field waiting for "Save" — the user
        expects it to persist the moment they flip it (settings_dialog.py
        wasn't touched at all, that flow is unchanged).
        """
        self.settings.clipboard_autodetect = self.clipboard_autodetect_var.get()
        save_settings(self.settings)

    def _check_clipboard_for_autofill(self) -> None:
        """Clipboard Auto-Detect — see the intro note in __init__.

        Reschedules itself with self.after() every ~800ms (first call in
        __init__, cancelled in _on_close). Keeps running even while the
        toggle is OFF, but does nothing in that case — a deliberate, cheap
        choice to avoid building a separate start/stop mechanism (a boolean
        check every 800ms has no measurable cost).

        Rule: if the clipboard link is DIFFERENT from _last_seen_clipboard
        and belongs to a KNOWN platform, the box is cleared and filled with
        the new link and analysis is triggered again, regardless of whether
        the box is currently full/empty. Dedup is still handled by the same
        (_last_seen_clipboard) mechanism — the same link sitting on the
        clipboard doesn't re-trigger repeatedly; it only fires when
        something GENUINELY NEW is copied to the clipboard.
        """
        if self.clipboard_autodetect_var.get():
            try:
                clipboard_text = self.clipboard_get().strip()
            except Exception:
                # Clipboard is empty, has no text (e.g. an image was
                # copied), or OS access failed right now — silently skip
                # this turn.
                clipboard_text = ""

            if clipboard_text and clipboard_text != self._last_seen_clipboard:
                self._last_seen_clipboard = clipboard_text
                # is_known_platform: only YouTube/TikTok/Instagram/Twitter
                # — unrelated text copied to the clipboard, or e.g. an
                # Amazon link, doesn't leak into the box (see providers.py).
                if ProviderRegistry.is_known_platform(clipboard_text):
                    self.url_entry.delete(0, "end")
                    self.url_entry.insert(0, clipboard_text)
                    self._on_analyze()

        self._clipboard_check_job = self.after(800, self._check_clipboard_for_autofill)

    def _refresh_texts(self) -> None:
        t = self.i18n.t
        self.title(t("app_title"))
        self.header_label.configure(text=t("header"))
        self.subtitle_label.configure(text=t("subtitle"))
        self.url_entry.configure(placeholder_text=t("url_placeholder"))
        self.analyze_btn.configure(text=t("analyze"))
        self.format_header.configure(text=t("format"))
        self.audio_quality_header.configure(text=t("audio_quality_header"))
        self.quality_header.configure(text=t("quality"))
        self.folder_header.configure(text=t("output_folder"))
        self.folder_btn.configure(text=t("select"))
        self.download_btn.configure(text=t("start_download"))
        self.status_label.configure(text=t("ready"))
        self.speed_label.configure(text=f"{t('speed')}: —")
        self.eta_label.configure(text=f"{t('remaining')}: —")
        self.settings_btn.configure(text=t("settings"))

        if not self._video_info:
            self.thumbnail_label.configure(text=t("preview"))
            self.title_label.configure(text=f"{t('title')}: —")
            for key in self.meta_labels:
                self.meta_labels[key].configure(text=f"{t(key)}: —")

    @staticmethod
    def _truncate_path(path: str, max_len: int = 36) -> str:
        if len(path) <= max_len:
            return path
        return "..." + path[-(max_len - 3) :]

    @staticmethod
    def _truncate_title(title: str, max_len: int = 52) -> str:
        """Truncates video titles keeping the START (unlike paths, the end is cut off)."""
        if len(title) <= max_len:
            return title
        return title[: max_len - 3] + "..."

    def _video_audio_bitrate_options(self) -> list[str]:
        """Options of the audio quality menu shown next to the video quality menu."""
        return [
            self.i18n.t("quality_best"),
            "320kbps", "256kbps", "192kbps", "160kbps", "128kbps", "64kbps", "32kbps",
        ]

    def _resolve_audio_bitrate(self, media_format: str, audio_selection_label: str) -> Optional[str]:
        """Converts the selected quality label into the audio_bitrate value
        downloader.py understands.
        """
        label = audio_selection_label.strip()
        if self.i18n.is_best_quality_label(label):
            return "best"
        if media_format in AUDIO_FORMATS:
            return label.lower().replace("kbps", "").strip() + "k"
        return label.lower().strip()

    def _set_busy(self, busy: bool) -> None:
        self._is_busy = busy
        state = "disabled" if busy else "normal"
        self.analyze_btn.configure(state=state)
        self.download_btn.configure(state=state)
        self.folder_btn.configure(state=state)

    def _on_format_change(self, choice: str) -> None:
        if choice in AUDIO_FORMATS:
            self.audio_quality_menu.grid_remove()
            self.audio_quality_header.grid_remove()
        else:
            self.audio_quality_menu.grid()
            self.audio_quality_header.grid()
            self.audio_quality_menu.configure(values=self._video_audio_bitrate_options())

        current_key = self.i18n.quality_key_from_label(self.quality_menu.get())

        if choice in AUDIO_FORMATS:
            options = self.i18n.audio_quality_options()
            self.quality_menu.configure(values=options)
            default_audio = self.i18n.t(getattr(self.settings, "default_audio_quality_key", "audio_320"))
            self.quality_menu.set(default_audio if default_audio in options else options[1])
        else:
            options = self.i18n.video_quality_options()
            self.quality_menu.configure(values=options)
            default = (
                self.i18n.quality_label_from_key(current_key)
                if current_key.startswith("quality_")
                else self.i18n.t("quality_best")
            )
            self.quality_menu.set(default if default in options else options[0])

    def _open_settings(self) -> None:
        if self._settings_window and self._settings_window.winfo_exists():
            self._settings_window.focus()
            return

        self._settings_window = SettingsDialog(
            parent=self,
            settings=self.settings,
            i18n=self.i18n,
            on_save=self._on_settings_saved,
        )

    def _open_history(self) -> None:
        if self._history_window and self._history_window.winfo_exists():
            self._history_window.focus()
            return

        self._history_window = HistoryDialog(
            parent=self,
            history_manager=self._history_manager,
            i18n=self.i18n,
        )

    def _on_settings_saved(self, settings: AppSettings) -> None:
        lang_changed = settings.language != self.settings.language
        background_changed = settings.background_image_path != self.settings.background_image_path
        self.settings = settings
        self.i18n = I18n(settings.language)

        ctk.set_appearance_mode(settings.theme)
        self._apply_settings_to_ui()
        self._refresh_texts()

        if background_changed:
            self._apply_background_image(settings.background_image_path)

        self._task_queue_manager.resize_workers(settings.concurrent_downloads)

        if lang_changed and self._video_info:
            self._update_video_info(self._video_info)

    def _on_select_folder(self) -> None:
        folder = filedialog.askdirectory(
            title=self.i18n.t("select_folder_title"),
            initialdir=str(self._output_dir),
        )
        if folder:
            self._output_dir = Path(folder)
            self.folder_label.configure(text=self._truncate_path(folder))

    def _show_error(self, title: str, message: str) -> None:
        self._show_notification_dialog(title, message, is_error=True)

    def _show_success(self, title: str, message: str) -> None:
        self._show_notification_dialog(title, message, is_error=False)

    def _show_notification_dialog(self, title: str, message: str, is_error: bool) -> None:
        """Custom Toplevel used instead of messagebox.showinfo/showerror.

        Windows' native MessageBox API (which tkinter.messagebox wraps) automatically plays its own
        system sound (Asterisk/Hand) based on the info/error icon - even if our code never calls it
        explicitly. tkinter.messagebox offers no way to suppress that. The only fix is to avoid the
        native dialog entirely and draw our own (silent) popup, so sound is now controlled solely
        through sound_notifications.

        Blocks like messagebox.showinfo() does (via self.wait_window) - the existing "show popup
        first, open folder on OK" ordering (see _handle_single_task_update/_finish_playlist_batch)
        depends on this blocking behavior being preserved.

        Exception: while the window is minimized to the system tray (self._tray_icon is set),
        opening a Toplevel is pointless - the user can't see it. In that case we fall back to
        pystray's native notification (icon.notify); if that fails (some Linux desktop environments
        may have no notification service) the window is restored and the normal dialog is shown.
        """
        if self._tray_icon is not None:
            try:
                self._tray_icon.notify(message, title)
                return
            except Exception as exc:
                logger.warning("Tray notification could not be shown, restoring the window: %r", exc)
                self._restore_from_tray()

        dialog = ctk.CTkToplevel(self)
        dialog.title(title)
        dialog.transient(self)
        dialog.grab_set()
        dialog.geometry("420x260")
        dialog.grid_columnconfigure(0, weight=1)
        dialog.grid_rowconfigure(1, weight=1)

        icon = "❌" if is_error else "✅"
        ctk.CTkLabel(dialog, text=icon, font=ctk.CTkFont(size=32)).grid(
            row=0, column=0, padx=20, pady=(16, 4)
        )

        text_box = ctk.CTkTextbox(dialog, wrap="word")
        text_box.grid(row=1, column=0, sticky="nsew", padx=20, pady=(0, 12))
        text_box.insert("1.0", message)
        text_box.configure(state="disabled")

        ctk.CTkButton(dialog, text=self.i18n.t("ok"), width=100, command=dialog.destroy).grid(
            row=2, column=0, pady=(0, 16)
        )

        dialog.update_idletasks()
        x = self.winfo_x() + (self.winfo_width() - dialog.winfo_width()) // 2
        y = self.winfo_y() + (self.winfo_height() - dialog.winfo_height()) // 2
        dialog.geometry(f"+{x}+{y}")

        self.wait_window(dialog)

    def _status_messages(self) -> dict[str, str]:
        t = self.i18n.t
        return {
            "downloading": t("downloading"),
            "converting": t("converting"),
            "completed": t("completed"),
        }

    def _run_in_thread(self, target, on_success=None) -> None:
        def worker() -> None:
            try:
                result = target()
                if on_success:
                    self.after(0, lambda r=result: on_success(r))
            except FFmpegNotFoundError as exc:
                err_msg = self.i18n.exception_message(exc)
                self.after(0, lambda: self._show_error(self.i18n.t("ffmpeg_error"), err_msg))
            except InvalidURLError as exc:
                err_msg = self.i18n.exception_message(exc)
                self.after(0, lambda: self._show_error(self.i18n.t("invalid_link"), err_msg))
            except NetworkError as exc:
                err_msg = self.i18n.exception_message(exc)
                self.after(0, lambda: self._show_error(self.i18n.t("network_error"), err_msg))
            except DownloadError as exc:
                err_msg = self.i18n.exception_message(exc)
                self.after(0, lambda: self._show_error(self.i18n.t("download_error"), err_msg))
            except Exception as exc:
                err_msg = self.i18n.exception_message(exc)
                self.after(0, lambda: self._show_error(self.i18n.t("download_error"), err_msg))
            finally:
                self.after(0, lambda: self._set_busy(False))

        if self._is_busy:
            return

        self._set_busy(True)
        threading.Thread(target=worker, daemon=True).start()


    def _get_empty_thumbnail(self) -> ctk.CTkImage:
        """Always returns a real (1x1 transparent) image instead of saying "no image".

        Root cause: when configure(image=None) is called, Tkinter tries to release the previous
        PhotoImage reference; if that reference has already been invalidated by the garbage
        collector, it raises a "pyimage... doesn't exist" TclError. Instead we always switch to a
        VALID (empty but real) image and bypass that code path entirely. The image is kept
        permanently on self (created once), so it is never garbage-collected itself either.
        """
        if self._empty_thumbnail is None:
            blank = Image.new("RGBA", (1, 1), (0, 0, 0, 0))
            self._empty_thumbnail = ctk.CTkImage(light_image=blank, dark_image=blank, size=(1, 1))
        return self._empty_thumbnail

    def _set_main_thumbnail(self, image: Optional[Image.Image], placeholder_text: Optional[str] = None) -> None:
        """Updates the large preview box on the left.

        Shared logic between _update_video_info, _update_playlist_info (main cover) and clicking a
        playlist row (_on_entry_click).
        """
        t = self.i18n.t
        if image:
            img = image.copy()
            img.thumbnail((240, 135), Image.Resampling.LANCZOS)
            self._thumbnail_ref = ctk.CTkImage(
                light_image=img,
                dark_image=img,
                size=(240, 135),
            )
            self.thumbnail_label.configure(image=self._thumbnail_ref, text="")
            # Reference pinning: also attach the image to the widget's own attribute
            # so it isn't garbage collected.
            self.thumbnail_label.image = self._thumbnail_ref
        else:
            # NOTE: always use a valid empty image INSTEAD of configure(image=None)
            # (see the _get_empty_thumbnail docstring).
            empty = self._get_empty_thumbnail()
            self._thumbnail_ref = empty
            self.thumbnail_label.image = empty
            self.thumbnail_label.configure(image=empty, text=placeholder_text or t("no_preview"))

    def _update_video_info(self, info: VideoInfo) -> None:
        self._video_info = info
        t = self.i18n.t

        self.title_label.configure(text=f"{t('title')}: {info.title}")
        self.meta_labels["platform"].configure(text=f"{t('platform')}: {info.platform}")
        self.meta_labels["channel"].configure(text=f"{t('channel')}: {info.channel}")
        self.meta_labels["duration"].configure(
            text=f"{t('duration')}: {format_duration_display(info.duration)}"
        )
        self.meta_labels["upload_date"].configure(
            text=f"{t('upload_date')}: {format_upload_date(info.upload_date_raw, self.settings.language)}"
        )
        self.meta_labels["views"].configure(
            text=f"{t('views')}: {format_count(info.view_count)}"
        )
        self.meta_labels["likes"].configure(
            text=f"{t('likes')}: {format_count(info.like_count)}"
        )

        dislike_text = format_count(info.dislike_count)
        if info.dislike_count is None and info.platform == "YouTube":
            dislike_text = t("hidden")
        self.meta_labels["dislikes"].configure(
            text=f"{t('dislikes')}: {dislike_text}"
        )

        self._set_main_thumbnail(info.thumbnail_image)

        if info.error:
            # This VideoInfo represents an error/unavailable state (e.g. a hidden or
            # deleted video). Instead of "analysis_done" we show a clear status
            # message; analyze_url is not called again.
            self.status_label.configure(text=t("video_unavailable", error=info.error))
        else:
            self.status_label.configure(text=t("analysis_done"))
        self.progress_bar.set(0)
        self.speed_label.configure(text=f"{t('speed')}: —")
        self.eta_label.configure(text=f"{t('remaining')}: —")

    def _show_playlist_panel(self) -> None:
        """Shows the playlist panel.

        FIX (the window animation used to "glitch" with large playlists): the panel is now gridded
        when the animation has COMPLETELY finished (on_complete), not DURING the animation.
        Previously the panel was grid()-ed BEFORE the animation started - with a playlist of
        hundreds of rows, every animation step (10 of them, ~15 ms apart) tried to re-layout ALL
        those rows, so the window "jittered" and couldn't fully reach the target width in the last
        step (labels got clipped). Now the window first grows (empty/narrow) to the target width,
        and the panel CONTENT is laid out only once, at the very end.
        """
        width, height = (int(v) for v in self._playlist_geometry.split("x"))

        def reveal_panel() -> None:
            self.playlist_panel.grid(row=0, column=2, rowspan=2, padx=(0, 16), pady=0, sticky="nsew")

        self._smooth_resize(width, height, on_complete=reveal_panel)

    def _hide_playlist_panel(self) -> None:
        self.playlist_panel.grid_remove()
        width, height = (int(v) for v in self._base_geometry.split("x"))
        self._smooth_resize(width, height)

    def _sync_select_all_button_text(self) -> None:
        if not self._playlist_info:
            return
        if len(self._selected_indices) >= len(self._playlist_info.entries):
            self.playlist_select_btn.configure(text=self.i18n.t("deselect_all"))
        else:
            self.playlist_select_btn.configure(text=self.i18n.t("select_all"))

    def _on_entry_toggle(self, idx: int) -> None:
        var = self._entry_vars.get(idx)
        if var is None:
            return
        if var.get():
            self._selected_indices.add(idx)
        else:
            self._selected_indices.discard(idx)
        self._sync_select_all_button_text()

    def _on_toggle_select_all(self) -> None:
        if not self._playlist_info:
            return

        select_all = len(self._selected_indices) < len(self._playlist_info.entries)
        for idx, var in self._entry_vars.items():
            var.set(select_all)

        if select_all:
            self._selected_indices = {entry.index for entry in self._playlist_info.entries}
        else:
            self._selected_indices.clear()

        self._sync_select_all_button_text()

    def _update_playlist_info(self, playlist: PlaylistInfo) -> None:
        """Builds the checkbox panel when a PlaylistInfo analysis result arrives."""
        self._playlist_info = playlist
        self._video_info = None
        self._selected_indices = {entry.index for entry in playlist.entries}
        self._entry_vars = {}
        self._entry_thumb_labels = {}
        self._entry_thumb_images = {}
        self._entry_thumb_refs = {}
        self._selected_preview_index = None

        # Clear rows left over from the previous analysis (so they don't collide when
        # re-analyzing)
        for widget in self.playlist_scroll.winfo_children():
            widget.destroy()

        t = self.i18n.t
        self.playlist_header_label.configure(
            text=f"{t('title')}: {playlist.title}\n({playlist.entry_count} video)"
        )

        for entry in playlist.entries:
            var = ctk.BooleanVar(value=True)
            self._entry_vars[entry.index] = var

            row_frame = ctk.CTkFrame(self.playlist_scroll, fg_color="transparent")
            row_frame.grid(row=entry.index - 1, column=0, sticky="ew", pady=2)
            row_frame.grid_columnconfigure(2, weight=1)

            checkbox = ctk.CTkCheckBox(
                row_frame,
                text="",
                width=20,
                variable=var,
                command=lambda idx=entry.index: self._on_entry_toggle(idx),
            )
            checkbox.grid(row=0, column=0, padx=(0, 6), sticky="w")

            # Small 32x32 thumbnail icon - a gray placeholder at first; it is replaced
            # when the real image is loaded lazily in the background.
            thumb_label = ctk.CTkLabel(
                row_frame,
                text="",
                width=32,
                height=32,
                fg_color=("gray85", "gray25"),
                corner_radius=4,
                cursor="hand2",
            )
            thumb_label.grid(row=0, column=1, padx=(0, 6), sticky="w")
            self._entry_thumb_labels[entry.index] = thumb_label

            duration_text = format_duration_display(entry.duration) if entry.duration else "—"
            entry_label = ctk.CTkLabel(
                row_frame,
                text=f"{entry.index}. {entry.title}  ({duration_text})",
                anchor="w",
                justify="left",
                wraplength=160,
                font=ctk.CTkFont(size=12),
                cursor="hand2",
            )
            entry_label.grid(row=0, column=2, sticky="w")

            # Clicking a row (on its thumbnail or title) shows a preview in the left
            # panel
            for widget in (row_frame, thumb_label, entry_label):
                widget.bind("<Button-1>", lambda _event, e=entry: self._on_entry_click(e))

        self._sync_select_all_button_text()

        # FIX (window animation "glitching"): the loop above creates new widgets (checkbox
        # + thumbnail + label) for EVERY video in the playlist. Tk computes their layout
        # not immediately but when the event loop goes idle. When _show_playlist_panel()
        # then starts growing the window in 10 animation steps right away, Tk tries to lay
        # out dozens of new widgets and to process a new geometry() every ~15 ms at the
        # same time; when the two collide the window can "jitter" and fail to reach its
        # target size (clipped labels were a symptom). update_idletasks() forces Tk to
        # catch up here - the layout of all new widgets is fully computed BEFORE the
        # animation starts, so the animation only deals with the outer window size.
        self.update_idletasks()
        self._show_playlist_panel()

        # Reset the single-video metadata fields to suit the playlist context
        self.title_label.configure(text=f"{t('title')}: {playlist.title}")
        for key in self.meta_labels:
            self.meta_labels[key].configure(text=f"{t(key)}: —")
        self.meta_labels["channel"].configure(text=f"{t('channel')}: {playlist.uploader}")

        # Main thumbnail: for playlist analysis, downloader.py has already resolved it
        # through its fallback chain (the first video if the playlist has no cover).
        self._set_main_thumbnail(playlist.thumbnail_image)

        self.status_label.configure(text=t("analysis_done"))
        self.progress_bar.set(0)
        self.speed_label.configure(text=f"{t('speed')}: —")
        self.eta_label.configure(text=f"{t('remaining')}: —")

        # Load the row thumbnails gradually in the background without freezing the UI
        self._load_playlist_thumbnails_async(playlist)

    def _load_playlist_thumbnails_async(self, playlist: PlaylistInfo) -> None:
        """Lazily loads the 32x32 icons of the playlist rows in a background thread.

        Each entry's thumbnail is downloaded separately and handed to the UI with `self.after(0,
        ...)` as soon as it is ready; so the app doesn't freeze and the icons update one by one, as
        if they were "appearing". If the user starts a new analysis before this finishes, stale
        results are skipped by a token comparison.

        A short delay (THUMBNAIL_FETCH_DELAY) is inserted between requests, to avoid hitting the
        platform with many rapid requests on large playlists and running into rate limits.
        """
        THUMBNAIL_FETCH_DELAY = 0.15  # saniye

        self._playlist_load_token += 1
        token = self._playlist_load_token

        def worker() -> None:
            for entry in playlist.entries:
                if token != self._playlist_load_token:
                    return  # The user started a new analysis; this job is stale now
                if not entry.thumbnail_url:
                    continue

                image = load_thumbnail(entry.thumbnail_url)
                if image is not None:
                    # To use memory efficiently, cache a small copy that is
                    # just big enough for the preview instead of the FULL-size
                    # image. The original 'image' has no references left when
                    # this function returns and is freed right away by
                    # CPython's reference-counting GC (no extra gc.collect()
                    # call is needed; it would even hurt performance
                    # needlessly).
                    image.thumbnail((320, 180), Image.Resampling.LANCZOS)
                    self.after(0, lambda e=entry, img=image, tok=token: self._apply_entry_thumbnail(e, img, tok))

                # A short delay so we don't hit the platform with too many rapid
                # requests
                time.sleep(THUMBNAIL_FETCH_DELAY)

        threading.Thread(target=worker, daemon=True).start()

    def _apply_entry_thumbnail(self, entry, pil_image: Image.Image, token: int) -> None:
        """Applies a thumbnail loaded in the background to its row and (if needed) to the main
        panel.
        """
        if token != self._playlist_load_token:
            return  # A new analysis may have started before we got back to the main thread

        self._entry_thumb_images[entry.index] = pil_image

        label = self._entry_thumb_labels.get(entry.index)
        if label is not None and label.winfo_exists():
            icon = pil_image.copy()
            icon.thumbnail((32, 32), Image.Resampling.LANCZOS)
            ctk_img = ctk.CTkImage(light_image=icon, dark_image=icon, size=(32, 32))
            self._entry_thumb_refs[entry.index] = ctk_img  # keep the reference alive (against GC)
            label.image = ctk_img  # extra pinning: let the widget hold its own reference too
            label.configure(image=ctk_img, text="")

        # If this entry is currently previewed in the left panel, update the large image
        # too
        if self._selected_preview_index == entry.index:
            self._set_main_thumbnail(pil_image)

    def _on_entry_click(self, entry) -> None:
        """When a playlist row is clicked, shows ONLY that video's info in the left panel.

        The entry data from extract_flat (title, duration, thumbnail) is shown immediately; then
        the video's full metadata (channel, views, likes, upload date, etc.) is fetched in the
        background and, when ready, the panel is updated with the real data through
        _update_video_info.

        CRITICAL: this whole function is wrapped in try/except. For example, if entry.url comes
        back empty/invalid for a hidden/deleted video, or some unexpected data problem occurs, the
        error is stopped here and a clear message is shown to the user - otherwise an exception
        cutting the function halfway could leave the state inconsistent, which could make the next
        click not work either and create a feeling of the app being "locked up".
        """
        try:
            self._selected_preview_index = entry.index
            t = self.i18n.t

            # 1) The minimum information we can show immediately (without waiting for
            # the network)
            self.title_label.configure(text=f"{t('title')}: {entry.title}")
            for key in self.meta_labels:
                self.meta_labels[key].configure(text=f"{t(key)}: —")
            self.meta_labels["duration"].configure(
                text=f"{t('duration')}: {format_duration_display(entry.duration) if entry.duration else '—'}"
            )
            self.status_label.configure(text=self.i18n.t("video_details_loading"))

            cached_image = self._entry_thumb_images.get(entry.index)
            if cached_image is not None:
                self._set_main_thumbnail(cached_image)
            else:
                # Not loaded in the background yet; _apply_entry_thumbnail updates
                # it automatically when it is ready.
                self._set_main_thumbnail(None, placeholder_text=self.i18n.t("loading"))

            # If entry.url is empty (e.g. a hidden/deleted video couldn't be
            # normalized) we don't send it to the background at all; analyze_url would
            # raise InvalidURLError anyway, so we stop early here with a clear
            # message.
            if not entry.url:
                self.status_label.configure(text=self.i18n.t("video_no_download_link"))
                self._set_main_thumbnail(cached_image, placeholder_text=self.i18n.t("no_preview"))
                return

            # 2) The video's full metadata (channel, views, likes, etc.) is fetched in
            # the background
            self._fetch_entry_details_async(entry)
        except Exception as exc:
            # Whatever happens, the function ends safely here; state isn't left
            # inconsistent and the next click keeps working normally.
            logger.error("_on_entry_click error (entry=%r): %r", getattr(entry, "title", "?"), exc, exc_info=True)

            # We give text/state feedback first - so it reaches the user even if the
            # thumbnail step fails somehow.
            self.status_label.configure(text=self.i18n.t("video_preview_failed", error=exc))

            # Thumbnail cleanup is done in a separate, self-contained step: first set
            # the widget's own 'image' reference (on the Python side) directly to
            # None, THEN configure it with a real (empty) CTkImage. Separating these
            # two steps prevents a possible TclError from blocking the status_label
            # update.
            try:
                self.thumbnail_label.image = None
                empty = self._get_empty_thumbnail()
                self.thumbnail_label.configure(image=empty, text=self.i18n.t("no_preview"))
                self.thumbnail_label.image = empty
                self._thumbnail_ref = empty
            except Exception as thumb_exc:
                # If even resetting the thumbnail fails we swallow the error - the
                # status_label has already been updated, so the user isn't left
                # with nothing.
                logger.warning("Thumbnail reset error (swallowed): %r", thumb_exc)

    def _fetch_entry_details_async(self, entry) -> None:
        """Fetches the full VideoInfo of the clicked playlist entry in the background."""
        self._entry_detail_token += 1
        request_token = self._entry_detail_token

        def worker() -> None:
            try:
                # CRITICAL FIX: same as the fix in _on_analyze - this call also
                # wasn't passing cookie_source/cookie_file_path.
                provider = ProviderRegistry.resolve(
                    entry.url,
                    cookie_source=self.settings.cookie_source,
                    cookie_file_path=self.settings.cookie_file_path or None,
                )
                video_info = provider.get_info(entry.url)
            except Exception as exc:
                # Instead of swallowing the error silently we log it - so we can
                # see where the app got stuck (which entry, which error).
                logger.error("Could not fetch video details (entry=%r): %r", entry.title, exc, exc_info=True)
                # Instead of returning None and running a separate "error" code
                # path, we mark the error in the VideoInfo.error field - so
                # _update_video_info goes through a single, consistent render path
                # and there is no need to call provider.get_info again and again
                # or to invent different states.
                video_info = VideoInfo(
                    title=entry.title,
                    duration=entry.duration or 0,
                    thumbnail_url=entry.thumbnail_url,
                    platform=self.i18n.t("history_unknown_platform"),
                    upload_date_raw="",
                    channel="—",
                    view_count=None,
                    like_count=None,
                    dislike_count=None,
                    thumbnail_image=None,
                    error=self.i18n.exception_message(exc),
                )

            self.after(0, lambda: self._apply_entry_details(entry, video_info, request_token))

        threading.Thread(target=worker, daemon=True).start()

    def _apply_entry_details(
        self,
        entry,
        video_info: Optional[VideoInfo],
        request_token: int,
    ) -> None:
        """Applies the full video details fetched in the background to the left panel (with a stale
        guard).
        """
        if request_token != self._entry_detail_token:
            return  # The user clicked another video in the meantime; this result is stale now
        if self._selected_preview_index != entry.index:
            return  # Extra safety: the preview may have moved to another entry

        if video_info is None:
            # Normally we should no longer end up here (the worker always returns a
            # VideoInfo, even on error) - this is just an extra safety net.
            self.status_label.configure(text=self.i18n.t("video_details_failed"))
            return

        # Even on error, if the row already has a loaded small thumbnail (the user saw it
        # in the playlist list), keep showing it in the large panel too - a familiar image
        # instead of an empty box.
        if video_info.error and video_info.thumbnail_image is None:
            cached_image = self._entry_thumb_images.get(entry.index)
            if cached_image is not None:
                video_info.thumbnail_image = cached_image

        try:
            # _update_video_info fills all metadata fields (channel, views, likes,
            # date, thumbnail) with this video's real data - the playlist
            # panel/selections aren't affected. If info.error is set, it automatically
            # shows "Video unavailable: ..." in the status_label.
            self._update_video_info(video_info)
        except Exception as exc:
            # CRITICAL: without this try/except, an error raised here (e.g. a broken
            # unicode title that Tkinter can't render) would leave the status_label
            # stuck on "Loading..." forever. Now the user always sees a result
            # (success or a clear error).
            logger.error("_update_video_info render error (entry=%r): %r", entry.title, exc, exc_info=True)
            self.status_label.configure(text=self.i18n.t("video_details_render_failed", error=exc))

    def _handle_analysis_result(self, result) -> None:
        """Splits the flow by the type of the provider.get_info() result (VideoInfo/PlaylistInfo).
        """
        if isinstance(result, PlaylistInfo):
            self._update_playlist_info(result)
        else:
            self._playlist_info = None
            self._selected_indices = set()
            self._entry_vars = {}
            self._selected_preview_index = None
            # Invalidate pending playlist thumbnail/detail jobs (stale guard)
            self._playlist_load_token += 1
            self._entry_detail_token += 1
            self._hide_playlist_panel()
            self._update_video_info(result)

    def _on_analyze(self) -> None:
        url = self.url_entry.get().strip()
        if not url:
            self._show_error(self.i18n.t("missing_url"), self.i18n.t("enter_url"))
            return

        self._current_url = url
        self.status_label.configure(text=self.i18n.t("analyzing"))

        def task():
            # Resolve the Provider that matches the URL's platform (see providers.py)
            # and run the analysis through it - so platform-specific settings such as
            # extractor_args apply at the ANALYSIS stage just as they do at download
            # time (consistency for TikTok/Twitter).
            #
            # CRITICAL FIX (the "silently falls back to auto" bug): this call did NOT
            # pass cookie_source/cookie_file_path AT ALL, so it fell back to the
            # default "auto" of ProviderRegistry.resolve() - even if the user chose
            # "Manual cookies.txt" in Settings, the ANALYSIS stage always ran with
            # "auto" (trying browser cookies and hitting DPAPI). This was exactly the
            # root cause of Instagram failing with "empty media response" before the
            # Download button was ever pressed.
            provider = ProviderRegistry.resolve(
                url,
                cookie_source=self.settings.cookie_source,
                cookie_file_path=self.settings.cookie_file_path or None,
            )
            return provider.get_info(url)

        self._run_in_thread(task, on_success=self._handle_analysis_result)

    def _update_progress(self, progress: ProgressInfo) -> None:
        t = self.i18n.t
        self.progress_bar.set(progress.percent / 100)
        self.status_label.configure(text=progress.status)
        self.speed_label.configure(text=f"{t('speed')}: {progress.speed}")
        self.eta_label.configure(text=f"{t('remaining')}: {progress.eta}")

    def _on_download(self) -> None:
        # BUSY-LOCK (double-click protection): the existing mechanism that disables
        # analyze_btn/download_btn/folder_btn together is used here too, so that rapid
        # repeated clicks can't queue the same task twice (the risk of an "orphaned
        # download task": a second click overwrote _single_task_id and silently dropped
        # the first task from the UI). _set_busy(False) is called in
        # _handle_single_task_update and _finish_playlist_batch when the task completes or
        # fails.
        if self._is_busy:
            return

        if self._playlist_info is not None:
            self._set_busy(True)
            self._on_download_playlist()
            return

        url = self.url_entry.get().strip() or self._current_url
        if not url:
            self._show_error(self.i18n.t("missing_url"), self.i18n.t("analyze_first"))
            return

        media_format = self.format_menu.get()
        selected_quality = self.quality_menu.get()
        quality_key = self.i18n.quality_key_from_label(selected_quality)

        if media_format in AUDIO_FORMATS:
            audio_bitrate = self._resolve_audio_bitrate(media_format, selected_quality)
        else:
            audio_bitrate = self._resolve_audio_bitrate(media_format, self.audio_quality_menu.get())

        t = self.i18n.t
        self.progress_bar.set(0)
        self.status_label.configure(text=t("download_starting"))
        self.speed_label.configure(text=f"{t('speed')}: -")
        self.eta_label.configure(text=f"{t('remaining')}: -")

        display_title = self._video_info.title if self._video_info else url
        video_platform = self._video_info.platform if self._video_info else ""
        video_thumbnail_url = self._video_info.thumbnail_url if self._video_info else None

        task = DownloadTask(
            url=url,
            media_format=media_format,
            quality_key=quality_key,
            output_dir=self._output_dir,
            audio_bitrate=audio_bitrate,
            filename_template=self.settings.filename_template,
            embed_thumbnail=self.settings.embed_thumbnail,
            concurrent_fragments=self.settings.concurrent_fragments,
            status_messages=self._status_messages(),
            display_title=display_title,
            platform=video_platform,
            thumbnail_url=video_thumbnail_url,
            cookie_source=self.settings.cookie_source,
            cookie_file_path=self.settings.cookie_file_path or None,
            download_subtitles=getattr(self.settings, "download_subtitles", False),
            subtitle_langs=getattr(self.settings, "subtitle_langs", None),
            speed_limit_kbps=getattr(self.settings, "speed_limit_kbps", 0),
        )

        # We track this single task as a standalone download, separate from the playlist
        # batch state.
        self._playlist_batch = None
        self._single_task_id = task.task_id

        self.pause_btn.configure(text="⏸️")
        self._single_control_frame.grid()

        self._set_busy(True)
        self._task_queue_manager.enqueue(task)

    def _on_download_playlist(self) -> None:
        """Adds all selected playlist videos to the queue.

        The downloads themselves are no longer synchronous/thread-based here; the
        TaskQueueManager's worker pool processes these tasks in the background (as many in parallel
        as the concurrent_downloads setting). Progress/completion notifications arrive through
        _on_task_update -> _handle_playlist_task_update.
        """
        if not self._selected_indices:
            self._show_error(self.i18n.t("missing_url"), self.i18n.t("select_at_least_one_video"))
            return

        playlist = self._playlist_info
        selected_entries = sorted(
            (entry for entry in playlist.entries if entry.index in self._selected_indices),
            key=lambda entry: entry.index,
        )

        media_format = self.format_menu.get()
        selected_quality = self.quality_menu.get()
        quality_key = self.i18n.quality_key_from_label(selected_quality)

        if media_format in AUDIO_FORMATS:
            audio_bitrate = self._resolve_audio_bitrate(media_format, selected_quality)
        else:
            audio_bitrate = self._resolve_audio_bitrate(media_format, self.audio_quality_menu.get())

        t = self.i18n.t
        self.progress_bar.set(0)
        self.status_label.configure(text=t("download_starting"))
        self.speed_label.configure(text=f"{t('speed')}: -")
        self.eta_label.configure(text=f"{t('remaining')}: -")

        # Kept separate so it doesn't collide with the single-download state.
        self._single_task_id = None
        self._playlist_batch = {
            "total": len(selected_entries),
            "task_ids": set(),
            "completed": 0,
            "failed": [],  # (display_title, error_message) pairs
            "cancelled": 0,
            "label": self.i18n.t("batch_label_playlist"),  # see _on_batch_urls_submitted - the same mechanism is also used with the "Bulk download" label
            "finished_notified": False,  # guarantees _finish_playlist_batch fires only once
            # CRITICAL FIX (overcounting): task_queue.py's _notify() passes the SAME
            # DownloadTask object (without copying) into the closure. When the worker
            # thread goes RUNNING -> COMPLETED quickly, the two callbacks queued to
            # the main thread in order (one stale RUNNING, one real COMPLETED) can
            # both read task.status as "COMPLETED" at the same time. That made the
            # counter increase twice for a single task (like 4/3). processed_ids
            # de-duplicates by task_id, guaranteeing that each task contributes to the
            # completed/failed counters AT MOST ONCE.
            "processed_ids": set(),
        }

        batch = self._playlist_batch
        # We reset the dashboard state for this batch.
        self._playlist_row_data = {}
        self._playlist_row_widgets = {}
        self._dirty_row_ids = set()

        for entry in selected_entries:
            # PlaylistInfo has no .platform field, so this stays empty for playlists;
            # getattr(..., "") keeps it safe if a field is added later.
            # _record_history falls back to an "Unknown" label for tasks without a
            # platform.
            playlist_platform = getattr(self._playlist_info, "platform", "")

            task = DownloadTask(
                url=entry.url,
                media_format=media_format,
                quality_key=quality_key,
                output_dir=self._output_dir,
                audio_bitrate=audio_bitrate,
                filename_template=self.settings.filename_template,
                embed_thumbnail=self.settings.embed_thumbnail,
                concurrent_fragments=self.settings.concurrent_fragments,
                status_messages=self._status_messages(),
                display_title=entry.title,
                platform=playlist_platform,
                thumbnail_url=entry.thumbnail_url,
                cookie_source=self.settings.cookie_source,
                cookie_file_path=self.settings.cookie_file_path or None,
                download_subtitles=getattr(self.settings, "download_subtitles", False),
                subtitle_langs=getattr(self.settings, "subtitle_langs", None),
                speed_limit_kbps=getattr(self.settings, "speed_limit_kbps", 0),
            )
            batch["task_ids"].add(task.task_id)
            # NOTE: we don't create a WIDGET here yet - only a lightweight data
            # record. The actual row widget is created LAZILY in _sync_dashboard_rows
            # when the task receives its first update (when a worker starts processing
            # it). See that method's docstring.
            self._playlist_row_data[task.task_id] = {
                "title": entry.title,
                "status": self.i18n.t("dashboard_pending"),
                "percent": 0.0,
            }
            self._task_queue_manager.enqueue(task)

        # CRITICAL (visual clutter): in playlist mode the old single-line status_label +
        # main progress_bar (including speed/eta, all inside progress_frame) are no longer
        # needed - each video's own status is already visible in the Dashboard. We hide
        # them COMPLETELY with grid_remove() (when row 5 becomes empty the Dashboard moves
        # up, leaving no gap). They are shown again when the batch finishes
        # (_finish_playlist_batch).
        self.progress_frame.grid_remove()

        self.dashboard_frame.grid()
        # We DON'T change the width (it stays 1180 if the playlist panel is open, 820
        # otherwise) - only the height grows to make room for the Dashboard.
        current_width, _ = self._current_geometry_wh()
        dashboard_height = int(self._dashboard_geometry.split("x")[1])
        self._smooth_resize(current_width, dashboard_height)
        self._start_dashboard_sync()

    def _record_history(self, task: DownloadTask) -> None:
        """Records a successfully completed task in the Download History (history.json).

        Called from the COMPLETED branch of both _handle_single_task_update and
        _handle_playlist_task_update - since task_id de-duplication is already done in those two
        places (see _notified_task_ids / processed_ids), no extra guard is needed here: this
        function is triggered from a point that is guaranteed to run at most once per task_id.
        """
        if not task.result_path:
            return  # COMPLETED but no result_path (unexpected) - skip recording
        try:
            self._history_manager.add_entry(
                HistoryEntry(
                    title=task.display_title or task.url,
                    platform=task.platform or self.i18n.t("history_unknown_platform"),
                    file_path=str(task.result_path),
                    thumbnail_url=task.thumbnail_url,
                )
            )
        except OSError as exc:
            # Failing to write history.json must not invalidate the download itself -
            # we only log it and don't show the user a separate error popup.
            logger.error("Could not save download history (task=%s): %r", task.task_id, exc, exc_info=True)

    def _handle_single_task_update(self, task: DownloadTask) -> None:
        """Handles the status update of a single (non-playlist) DownloadTask."""
        t = self.i18n.t

        if task.status == TaskStatus.RUNNING:
            self.pause_btn.configure(text="⏸️", state="normal")
            if task.progress:
                self._update_progress(task.progress)
            else:
                self.status_label.configure(text=t("download_starting"))
            return

        if task.status == TaskStatus.PAUSED:
            self.pause_btn.configure(text="▶️", state="normal")
            self.status_label.configure(text=t("paused"))
            return

        if task.status == TaskStatus.CANCELLED:
            if task.task_id in self._notified_task_ids:
                return
            self._notified_task_ids.add(task.task_id)
            self.status_label.configure(text=t("download_cancelled"))
            self._single_control_frame.grid_remove()
            self._single_task_id = None
            self._set_busy(False)
            return

        if task.status == TaskStatus.COMPLETED:
            if task.task_id in self._notified_task_ids:
                return  # HARD LOCK: the notification for this task was already shown
            self._notified_task_ids.add(task.task_id)
            self._record_history(task)
            if self.settings.sound_notifications:
                sound_notifier.play_success(self.settings.success_sound_path, self.settings.success_sound_volume)

            self._update_progress(
                ProgressInfo(percent=100.0, speed="—", eta="00:00", status=t("completed"))
            )
            # ORDERING FIX ("the folder jumps in front of the popup"):
            # messagebox.showinfo() is ALREADY a blocking call - the next line doesn't
            # run until the user presses 'OK'. So no separate button callback is
            # needed: showing the popup FIRST and opening the folder AFTER it directly
            # guarantees the "popup first, folder after OK" behavior.
            #
            # FIX ("the custom sound and Windows' default success sound play at the
            # same time"): self.bell() used to be a SEPARATE sound mechanism here
            # (added before the sound_notifications system existed) - since
            # notify_on_complete AND sound_notifications are both on by default, it
            # overlapped with the (custom/selected) sound played by sound_notifier.
            # Sound is now ENTIRELY the responsibility of sound_notifications;
            # notify_on_complete ONLY controls the popup.
            if self.settings.notify_on_complete:
                self._show_success(t("download_complete"), t("file_saved", path=task.result_path))
            if self.settings.open_folder_after_download and task.result_path:
                open_folder_in_explorer(task.result_path.parent)
            self._single_control_frame.grid_remove()
            self._single_task_id = None
            self._set_busy(False)
        elif task.status == TaskStatus.FAILED:
            if task.task_id in self._notified_task_ids:
                return  # HARD LOCK: the same logic applies to the error notification
            self._notified_task_ids.add(task.task_id)
            if self.settings.sound_notifications:
                sound_notifier.play_error(self.settings.error_sound_path, self.settings.error_sound_volume)

            error_text = self.i18n.error_message(task.error_key, task.error_params, task.error or "")
            self.status_label.configure(text=t("download_failed_status", error=error_text))
            self._show_error(t("download_error"), f"{task.display_title or task.url}\n\n{error_text}")
            self._single_control_frame.grid_remove()
            self._single_task_id = None
            self._set_busy(False)

    def _handle_playlist_task_update(self, task: DownloadTask) -> None:
        """Handles the status update of a DownloadTask that belongs to a playlist batch.

        NOTE: since several videos download in parallel, a single progress_bar can't reflect each
        video separately with full precision; so we show it approximately as "ratio of completed
        tasks + the percentage of the most recently updated task". The speed/ETA labels also belong
        to the task that reported progress last.
        """
        if not self._playlist_batch:
            return
        batch = self._playlist_batch

        # Data update for the dashboard row - doesn't touch the widget; see the
        # _update_dashboard_row / _sync_dashboard_rows docstrings.
        self._update_dashboard_row(task)

        t = self.i18n.t
        total = batch["total"]
        finished = batch["completed"] + len(batch["failed"]) + batch.get("cancelled", 0)

        if task.status == TaskStatus.RUNNING:
            if task.progress:
                fraction = (finished + task.progress.percent / 100) / total
                self.progress_bar.set(min(max(fraction, 0.0), 1.0))
                self.speed_label.configure(text=f"{t('speed')}: {task.progress.speed}")
                self.eta_label.configure(text=f"{t('remaining')}: {task.progress.eta}")
            # CRITICAL FIX (flickering): we NEVER write task.display_title (the video
            # name) into the status_label - only a fixed, generic text. Also, calling
            # configure() repeatedly with the same text (even if the content doesn't
            # change) can cause visual flicker in Tk; so we update the text ONLY if it
            # actually changed (_set_status_label_if_changed).
            self._set_status_label_if_changed(
                self._batch_progress_text(batch, finished, total)
            )
            return

        if task.status not in (TaskStatus.COMPLETED, TaskStatus.FAILED, TaskStatus.CANCELLED):
            return  # PENDING/PAUSED - nothing to do for the counter yet

        # CRITICAL FIX (overcounting): if COMPLETED/FAILED was already processed for this
        # task_id (see the NOTE where _playlist_batch is initialized - a stale RUNNING
        # callback reading task.status after it was mutated), we ignore this notification
        # entirely. That way each video contributes to the counter AT MOST ONCE.
        if task.task_id in batch["processed_ids"]:
            return
        batch["processed_ids"].add(task.task_id)

        if task.status == TaskStatus.COMPLETED:
            # min(): the processed_ids de-duplication already guarantees this, but it
            # is an extra safety net so the displayed counter NEVER exceeds total.
            batch["completed"] = min(batch["completed"] + 1, total)
            self._record_history(task)
        elif task.status == TaskStatus.CANCELLED:
            batch["cancelled"] = batch.get("cancelled", 0) + 1
        else:  # TaskStatus.FAILED
            batch["failed"].append(
                (task.display_title, self.i18n.error_message(task.error_key, task.error_params, task.error or ""))
            )

        finished = min(batch["completed"] + len(batch["failed"]) + batch.get("cancelled", 0), total)
        self.progress_bar.set(finished / total if total else 1.0)
        # force=True: this is a "video finished" milestone - unlike RUNNING ticks it is a
        # rare and important event, so it must not be throttled and skipped without ever
        # showing on screen.
        self._set_status_label_if_changed(
            self._batch_progress_text(batch, finished, total), force=True
        )

        # CRITICAL FIX (double summary message / race condition): even when finished >=
        # total is true, we want to trigger _finish_playlist_batch ONLY once. E.g. while a
        # messagebox is modal, Tkinter's event loop can keep processing other after()
        # callbacks; this could rarely cause the same "finished" state to be processed a
        # second time. The finished_notified flag prevents that reliably.
        if finished >= total and not batch.get("finished_notified"):
            batch["finished_notified"] = True
            self._finish_playlist_batch(batch)

    def _apply_background_image(self, path: str) -> None:
        """Loads a background image path coming from Settings (or clears it).

        If `path` is empty the background is removed (back to the default window color). If loading
        fails (file deleted/corrupt/inaccessible) we silently clear the background - a wallpaper
        file must never crash the app; at worst it stays without an image.
        """
        if not path:
            self._background_image_source = None
            self._background_ctk_image = None
            self.background_label.configure(image=None)
            return

        try:
            self._background_image_source = Image.open(path).convert("RGBA")
        except Exception:
            self._background_image_source = None
            self._background_ctk_image = None
            self.background_label.configure(image=None)
            return

        self._render_background_image_for_size(self.winfo_width(), self.winfo_height())

    def _on_window_configure(self, event) -> None:
        """Fires every time the window size changes (including drag-resizing).

        CRITICAL (performance): <Configure> can fire dozens of times per second while dragging a
        resize; resizing with PIL every time could freeze the UI. We apply the same "debounce"
        pattern used in dashboard synchronization: if a job is pending on each event we cancel it
        and reschedule - the actual resize runs ONLY ONCE, ~150 ms after the dragging stops.
        """
        if event.widget is not self or not self._background_image_source:
            return
        if self._background_resize_job is not None:
            self.after_cancel(self._background_resize_job)
        self._background_resize_job = self.after(
            150,
            lambda: self._render_background_image_for_size(self.winfo_width(), self.winfo_height()),
        )

    def _render_background_image_for_size(self, width: int, height: int) -> None:
        self._background_resize_job = None
        if not self._background_image_source or width <= 1 or height <= 1:
            return
        self._background_ctk_image = ctk.CTkImage(
            light_image=self._background_image_source,
            dark_image=self._background_image_source,
            size=(width, height),
        )
        self.background_label.configure(image=self._background_ctk_image)

    def _current_geometry_wh(self) -> tuple[int, int]:
        """Reads width/height from the 'WxH+X+Y' format returned by self.geometry()."""
        size_part = self.geometry().split("+")[0]
        width_str, height_str = size_part.split("x")
        return int(width_str), int(height_str)

    def _smooth_resize(
        self,
        target_width: int,
        target_height: int,
        steps: int = 6,
        delay: int = 20,
        on_complete: Optional[Callable[[], None]] = None,
    ) -> None:
        """Moves the window to the target size gradually in `steps` steps instead of ABRUPTLY.

        Width AND height are animated together with linear interpolation. ALL size changes now
        (opening/closing the playlist analysis panel via
        `_show_playlist_panel`/`_hide_playlist_panel` AND opening/closing the download Dashboard
        via `_on_download_playlist`/`_finish_playlist_batch`) go through this function - there is
        no bare `self.geometry("WxH")` call left in the code (see _resize_step below, the only real
        geometry() call site).

        on_complete: called (once) when the animation finishes its last step. _show_playlist_panel
        grids the heavy playlist panel (which can have hundreds of widgets) EXACTLY HERE - when the
        animation is done; so the panel doesn't have to re-layout again and again on every
        animation step, only once after the animation stops.
        """
        if self._resize_animation_job is not None:
            self.after_cancel(self._resize_animation_job)
            self._resize_animation_job = None

        start_width, start_height = self._current_geometry_wh()
        if start_width == target_width and start_height == target_height:
            if on_complete is not None:
                on_complete()
            return  # already at the target, no animation needed

        self._resize_step(start_width, start_height, target_width, target_height, 1, steps, delay, on_complete)

    def _resize_step(
        self,
        start_width: int,
        start_height: int,
        target_width: int,
        target_height: int,
        step: int,
        total_steps: int,
        delay: int,
        on_complete: Optional[Callable[[], None]] = None,
    ) -> None:
        progress = step / total_steps
        next_width = round(start_width + (target_width - start_width) * progress)
        next_height = round(start_height + (target_height - start_height) * progress)
        self.geometry(f"{next_width}x{next_height}")
        # Force each step to render immediately - otherwise the next step scheduled with
        # after(15, ...) can fire before this step's drawing has finished, causing steps
        # to pile up in the queue (visual "jitter"), especially if a heavy panel (like the
        # playlist list) is being laid out at the same time.
        self.update_idletasks()

        if step >= total_steps:
            self._resize_animation_job = None
            if on_complete is not None:
                on_complete()
            return

        self._resize_animation_job = self.after(
            delay,
            lambda: self._resize_step(
                start_width, start_height, target_width, target_height, step + 1, total_steps, delay, on_complete
            ),
        )

    def _update_dashboard_row(self, task: DownloadTask) -> None:
        """Updates the lightweight data model (_playlist_row_data) for a Dashboard row.

        We deliberately do NOT touch the widget - the actual widget update happens in
        _sync_dashboard_rows, at a fixed pace. This separation is critical for performance: this
        method can be called on every task_update callback (i.e. dozens of times per second);
        writing a dict is cheap, configure()-ing a widget is expensive. Detailed reasoning is in
        the _sync_dashboard_rows docstring.
        """
        data = self._playlist_row_data.get(task.task_id)
        if data is None:
            return  # not part of this batch, or no record yet

        if task.status == TaskStatus.RUNNING:
            data["status"] = self.i18n.t("downloading")
            data["controls_state"] = "running"
            if task.progress:
                data["percent"] = max(0.0, min(task.progress.percent / 100, 1.0))
        elif task.status == TaskStatus.PAUSED:
            data["status"] = self.i18n.t("paused")
            data["controls_state"] = "paused"
        elif task.status == TaskStatus.COMPLETED:
            data["status"] = self.i18n.t("dashboard_completed")
            data["percent"] = 1.0
            data["controls_state"] = "done"
        elif task.status == TaskStatus.FAILED:
            data["status"] = self.i18n.t("dashboard_failed")
            data["controls_state"] = "done"
        elif task.status == TaskStatus.CANCELLED:
            data["status"] = self.i18n.t("dashboard_cancelled")
            data["controls_state"] = "done"
        else:
            return  # PENDING - the row already shows "Waiting", no need to mark it dirty

        self._dirty_row_ids.add(task.task_id)

    def _on_cancel_row(self, task_id: str) -> None:
        self._task_queue_manager.cancel(task_id)

    def _on_toggle_pause_row(self, task_id: str) -> None:
        task = self._task_queue_manager.get_task(task_id)
        if task is None:
            return
        if task.status == TaskStatus.PAUSED:
            self._task_queue_manager.resume(task_id)
        elif task.status == TaskStatus.RUNNING:
            self._task_queue_manager.pause(task_id)

    def _create_dashboard_row(self, title: str, task_id: str) -> dict:
        """Builds the widget group (frame + progress + status) for a single playlist row.

        Called LAZILY - see _sync_dashboard_rows. The row order is determined by the number of rows
        created so far (it matches download/completion order, not the playlist's original order - a
        deliberate choice made for simplicity; if wanted later, rows can be pinned to the original
        order with index-based grid()).
        """
        row_frame = ctk.CTkFrame(self.dashboard_frame, fg_color=("gray92", "gray20"))
        row_frame.grid(row=len(self._playlist_row_widgets), column=0, sticky="ew", padx=2, pady=2)
        row_frame.grid_columnconfigure(0, weight=1)

        title_label = ctk.CTkLabel(
            row_frame,
            text=self._truncate_title(title),
            anchor="w",
            font=ctk.CTkFont(size=12),
        )
        title_label.grid(row=0, column=0, sticky="ew", padx=(8, 4), pady=(6, 2))

        status_label = ctk.CTkLabel(
            row_frame,
            text=self.i18n.t("dashboard_pending"),
            anchor="e",
            width=90,
            font=ctk.CTkFont(size=11),
            text_color=("gray40", "gray60"),
        )
        status_label.grid(row=0, column=1, sticky="e", padx=(4, 8), pady=(6, 2))

        row_pause_btn = ctk.CTkButton(
            row_frame,
            text="⏸️",
            width=24,
            height=20,
            font=ctk.CTkFont(size=10),
            command=lambda tid=task_id: self._on_toggle_pause_row(tid),
        )
        row_pause_btn.grid(row=0, column=2, padx=(0, 2), pady=(6, 2))

        row_cancel_btn = ctk.CTkButton(
            row_frame,
            text="❌",
            width=24,
            height=20,
            font=ctk.CTkFont(size=10),
            fg_color="transparent",
            border_width=1,
            command=lambda tid=task_id: self._on_cancel_row(tid),
        )
        row_cancel_btn.grid(row=0, column=3, padx=(0, 8), pady=(6, 2))

        progress_bar = ctk.CTkProgressBar(row_frame, height=6)
        progress_bar.grid(row=1, column=0, columnspan=4, sticky="ew", padx=8, pady=(0, 6))
        progress_bar.set(0)

        return {
            "frame": row_frame,
            "title_label": title_label,
            "progress": progress_bar,
            "status_label": status_label,
            "pause_btn": row_pause_btn,
            "cancel_btn": row_cancel_btn,
        }

    def _start_dashboard_sync(self) -> None:
        """Starts the Dashboard synchronization loop (no-op if it is already running)."""
        if self._dashboard_sync_job is not None:
            return
        self._sync_dashboard_rows()

    def _sync_dashboard_rows(self) -> None:
        """Periodically (every 200 ms) updates the playlist Dashboard row widgets.

        CRITICAL (performance, for playlists with 100+ videos): _update_dashboard_row can be
        triggered on every task_update signal - with as many concurrent downloads as parallel
        workers, that can be dozens of times per second. If we configure()-ed the row's widget
        DIRECTLY on every signal, the widget update frequency would follow the incoming signal
        frequency and the UI thread could get clogged with a 100+ row playlist.

        Instead we use a two-layer design:
          1) Data (_playlist_row_data) is updated on every signal (cheap, just a dict).
          2) Widget synchronization happens at a FIXED pace (200 ms) and ONLY for rows marked
             "dirty" in that round. So the widget update frequency is independent of the signal
             frequency and has a fixed upper bound - the same whether the playlist has 3 or 300
             videos.

        Row widgets are also created LAZILY (when the first update arrives). Since the number of
        workers is limited (see max_workers in task_queue.py), the number of rows that are RUNNING
        at the same time (and therefore get their widgets created at the same time) stays naturally
        limited - instead of a sudden "startup burst" of 100+ widgets, they appear gradually as
        downloads progress.

        NOTE: this does not change the fact that CTkScrollableFrame keeps invisible rows in memory
        too (there is no native virtualization) - with very large playlists (several hundred+) the
        widget COUNT is still an upper bound. This fix only solves the lock-ups caused by the
        "update frequency". Real virtualization (building only the visible rows based on scroll
        position) is a separate and bigger job - if needed (if slowness is still seen during
        testing) it should be tackled in a separate step.
        """
        if not self._playlist_batch:
            self._dashboard_sync_job = None
            return

        dirty_ids, self._dirty_row_ids = self._dirty_row_ids, set()

        for task_id in dirty_ids:
            data = self._playlist_row_data.get(task_id)
            if data is None:
                continue
            row = self._playlist_row_widgets.get(task_id)
            if row is None:
                row = self._create_dashboard_row(data["title"], task_id)
                self._playlist_row_widgets[task_id] = row
            row["progress"].set(data["percent"])
            row["status_label"].configure(text=data["status"])

            controls_state = data.get("controls_state", "pending")
            if controls_state == "done":
                row["pause_btn"].configure(state="disabled")
                row["cancel_btn"].configure(state="disabled")
            elif controls_state == "paused":
                row["pause_btn"].configure(text="▶️", state="normal")
                row["cancel_btn"].configure(state="normal")
            else:  # "running" or "pending"
                row["pause_btn"].configure(text="⏸️", state="normal")
                row["cancel_btn"].configure(state="normal")

        self._dashboard_sync_job = self.after(200, self._sync_dashboard_rows)

    def _batch_progress_text(self, batch: dict, finished: int, total: int) -> str:
        """Localized "<label>: downloading... (finished/total completed)" text."""
        t = self.i18n.t
        label = batch.get("label") or t("batch_label_playlist")
        return t("batch_progress", label=label, finished=finished, total=total)

    def _set_status_label_if_changed(self, text: str, force: bool = False) -> None:
        """Updates status_label with both a 'did the content change' and a 'timeout' check.

        During a parallel playlist download, many RUNNING notifications can arrive at short
        intervals. There are two layers of protection:
          1) If the content is the same we don't call configure() at all (no unnecessary redraw).
          2) Even if the content changed, if 100 ms haven't passed since the last update we DEFER
             it - this stops high-frequency RUNNING ticks from making the UI "flash like a disco".
        force=True (e.g. for discrete, important events like completion/error) bypasses the
        throttle - such milestones are never deferred or lost.
        """
        now = time.monotonic()
        if not force:
            if self._last_status_text == text:
                return
            if now - self._last_status_update_time < 0.1:  # 100ms throttle
                return
        self._last_status_text = text
        self._last_status_update_time = now
        self.status_label.configure(text=text)

    def _finish_playlist_batch(self, batch: Optional[dict] = None) -> None:
        """Shows a summary when all tasks in the playlist are finished (all COMPLETED/FAILED).

        batch parameter: the caller (_handle_playlist_task_update) EXPLICITLY passes which batch it
        is finishing. This matters to prevent the following scenario: if the user starts a NEW
        playlist download while the summary window (a modal messagebox) is open,
        self._playlist_batch now points to that new batch - and if this function unconditionally
        sets self._playlist_batch to None when it finishes its work, it WIPES the state of the
        just-started playlist. Instead we reset it only if the batch we are still handling is the
        current one (by identity check).
        """
        if batch is None:
            batch = self._playlist_batch
        if not batch:
            return

        t = self.i18n.t
        succeeded = batch["completed"]
        failed = batch["failed"]
        cancelled = batch.get("cancelled", 0)

        self._update_progress(
            ProgressInfo(percent=100.0, speed="—", eta="00:00", status=t("completed"))
        )

        summary_lines = [t("batch_summary", succeeded=succeeded, failed=len(failed), cancelled=cancelled)]
        if failed:
            summary_lines.append("")
            summary_lines.append(t("batch_failed_videos_header"))
            for title, error in failed:
                summary_lines.append(f"- {title}: {error}")

        # Sound: ONE summary sound - we do NOT play one per video. An error sound if any
        # video failed, a success sound if all succeeded. Controlled by the same
        # sound_notifications setting as in _handle_single_task_update.
        if self.settings.sound_notifications:
            if failed:
                sound_notifier.play_error(self.settings.error_sound_path, self.settings.error_sound_volume)
            else:
                sound_notifier.play_success(self.settings.success_sound_path, self.settings.success_sound_volume)

        # ORDERING FIX (same note as in _handle_single_task_update): the popup is shown
        # FIRST (messagebox.showinfo is a blocking call - the next line doesn't run until
        # 'OK' is pressed) and the folder is opened AFTER. self.bell() was REMOVED (same
        # fix as above, consistent with the single-download branch: sound now comes ONLY
        # from sound_notifications; notify_on_complete only controls the popup).
        if self.settings.notify_on_complete:
            self._show_success(t("download_complete"), "\n".join(summary_lines))

        if self.settings.open_folder_after_download:
            # We use any completed task in the batch to open the folder once.
            for task_id in batch["task_ids"]:
                completed_task = self._active_tasks.get(task_id)
                if completed_task and completed_task.status == TaskStatus.COMPLETED and completed_task.result_path:
                    open_folder_in_explorer(completed_task.result_path.parent)
                    break

        # Release the BUSY-LOCK: at this point the playlist batch counts as fully finished
        # (whether it succeeded or failed), see the locking note in _on_download. It is
        # released regardless of which batch is still "active" (self._playlist_batch) -
        # thanks to the busy-lock, several batches can no longer race at the same time
        # anyway.
        self._set_busy(False)

        # CRITICAL: we reset only if the batch that is still ACTIVE is the same one we
        # just finished - otherwise (the scenario described in the docstring above) we
        # would accidentally wipe the state of a playlist that has just started. The same
        # guard applies to dashboard cleanup: if the user started a NEW playlist while the
        # modal was open, we must not delete that new batch's dashboard (widgets).
        if self._playlist_batch is batch:
            self._playlist_batch = None

            if self._dashboard_sync_job is not None:
                self.after_cancel(self._dashboard_sync_job)
                self._dashboard_sync_job = None
            for row in self._playlist_row_widgets.values():
                row["frame"].destroy()
            self._playlist_row_widgets.clear()
            self._playlist_row_data.clear()
            self._dirty_row_ids.clear()
            self.dashboard_frame.grid_remove()

            # The opposite of the visual clutter fix: we show again the old
            # status_label/progress_bar area (progress_frame) that we hid in playlist
            # mode - it will be used again now that we are back in single-download
            # mode.
            self.progress_frame.grid()

            current_width, _ = self._current_geometry_wh()
            base_height = int(self._base_geometry.split("x")[1])
            self._smooth_resize(current_width, base_height)


def run_app() -> None:
    """Starts the application."""
    app = MediaDownloaderApp()
    app.mainloop()