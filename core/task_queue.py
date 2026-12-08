"""Module that manages download jobs through a Producer-Consumer queue.

Producer: ui.py adds a DownloadTask with enqueue().
Queue: stdlib queue.Queue (thread-safe, FIFO).
Consumer: a pool of worker threads that take tasks from the queue, resolve the
matching Provider (see providers.py) and call provider.download().
On every status change, the on_task_update callback is run on the UI thread
via dispatch_to_main_thread.

Cancel / Pause: every DownloadTask carries its own cancel_event and
pause_event. These events are passed to provider.download(); the actual
waiting/aborting logic is implemented inside the progress hook in
downloader.py. task_queue only sets/clears the events here and reflects the
result in the task status.
"""

from __future__ import annotations

import logging
import queue
import threading
import uuid
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Callable, Optional

from core.downloader import DownloadError, ProgressInfo
from core.providers import ProviderRegistry

logger = logging.getLogger(__name__)


class TaskStatus(Enum):
    PENDING = "pending"
    RUNNING = "running"
    PAUSED = "paused"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


def _new_resume_event() -> threading.Event:
    """Default for pause_event: 'set' = not paused (running)."""
    event = threading.Event()
    event.set()
    return event


@dataclass
class DownloadTask:
    """A single download job added to the queue."""

    url: str
    media_format: str
    quality_key: str
    output_dir: Path
    audio_bitrate: Optional[str] = None
    filename_template: str = "%(title)s"
    embed_thumbnail: bool = True
    concurrent_fragments: int = 4
    status_messages: Optional[dict] = None

    display_title: str = ""

    platform: str = ""
    thumbnail_url: Optional[str] = None

    cookie_source: str = "auto"
    cookie_file_path: Optional[str] = None

    download_subtitles: bool = False
    subtitle_langs: Optional[list[str]] = None

    speed_limit_kbps: int = 0  # 0 = unlimited

    trim_start: Optional[float] = None  # seconds; None = from the beginning
    trim_end: Optional[float] = None  # seconds; None = to the end
    sponsorblock: str = "off"  # "off" / "mark" / "remove"
    embed_metadata: bool = False
    # Song tags written after download (Spotify songs; see core/tagger.py).
    tags: Optional[dict] = None

    # --- Runtime state ---
    task_id: str = field(default_factory=lambda: uuid.uuid4().hex)
    status: TaskStatus = field(default=TaskStatus.PENDING)
    progress: Optional[ProgressInfo] = None
    result_path: Optional[Path] = None
    error: Optional[str] = None
    # i18n key + format params of the error (see downloader.DownloadError.key);
    # the UI translates them with I18n.error_message(). `error` stays the
    # English fallback text.
    error_key: Optional[str] = None
    error_params: dict = field(default_factory=dict)

    # set() = cancelled. The worker checks this when it takes the task from
    # the queue and periodically during the download.
    cancel_event: threading.Event = field(default_factory=threading.Event)
    # clear() = paused (wait() blocks); set() = running/resumed.
    pause_event: threading.Event = field(default_factory=_new_resume_event)


TaskUpdateCallback = Callable[[DownloadTask], None]
DispatchFn = Callable[[Callable[[], None]], None]


class TaskQueueManager:
    """Producer-Consumer download queue manager based on queue.Queue."""

    def __init__(
        self,
        on_task_update: TaskUpdateCallback,
        dispatch_to_main_thread: DispatchFn,
        max_workers: int = 2,
    ) -> None:
        self._queue: "queue.Queue[Optional[DownloadTask]]" = queue.Queue()
        self._tasks: dict[str, DownloadTask] = {}
        self._lock = threading.Lock()
        self._workers: list[threading.Thread] = []
        self._on_task_update = on_task_update
        self._dispatch = dispatch_to_main_thread
        self._max_workers = max(1, max_workers)
        self._shutdown_event = threading.Event()
        self._started = False

    # ------------------------------------------------------------------
    # Producer
    # ------------------------------------------------------------------
    def enqueue(self, task: DownloadTask) -> str:
        with self._lock:
            self._tasks[task.task_id] = task
        self._queue.put(task)
        logger.info(
            "Download queued: task=%s platform=%s format=%s quality=%s",
            task.task_id, task.platform or "?", task.media_format, task.quality_key,
        )
        self._notify(task)
        return task.task_id

    def get_task(self, task_id: str) -> Optional[DownloadTask]:
        with self._lock:
            return self._tasks.get(task_id)

    def all_tasks(self) -> list[DownloadTask]:
        """Every task the manager knows about, in the order they were added."""
        with self._lock:
            return list(self._tasks.values())

    def forget(self, task_id: str) -> None:
        """Drops a finished task from the list (e.g. "clear finished")."""
        with self._lock:
            task = self._tasks.get(task_id)
            if task is not None and task.status in (
                TaskStatus.COMPLETED, TaskStatus.FAILED, TaskStatus.CANCELLED
            ):
                del self._tasks[task_id]

    def pending_count(self) -> int:
        return self._queue.qsize()

    # ------------------------------------------------------------------
    # Cancel / Pause — called from the UI
    # ------------------------------------------------------------------
    def cancel(self, task_id: str) -> None:
        """Cancels a task. Works for a PENDING (not yet processed) or
        RUNNING/PAUSED task. It is a no-op for a COMPLETED/FAILED/CANCELLED
        task.
        """
        task = self.get_task(task_id)
        if task is None or task.status in (
            TaskStatus.COMPLETED,
            TaskStatus.FAILED,
            TaskStatus.CANCELLED,
        ):
            return
        task.cancel_event.set()
        # If paused, wake it up so it can reach the cancel_event check and exit.
        task.pause_event.set()

    def pause(self, task_id: str) -> None:
        """Pauses a task, only if it is RUNNING."""
        task = self.get_task(task_id)
        if task is None or task.status != TaskStatus.RUNNING:
            return
        task.pause_event.clear()
        task.status = TaskStatus.PAUSED
        self._notify(task)

    def resume(self, task_id: str) -> None:
        """Resumes a task, only if it is PAUSED."""
        task = self.get_task(task_id)
        if task is None or task.status != TaskStatus.PAUSED:
            return
        task.status = TaskStatus.RUNNING
        task.pause_event.set()
        self._notify(task)

    # ------------------------------------------------------------------
    # Worker pool
    # ------------------------------------------------------------------
    def start(self, num_workers: Optional[int] = None) -> None:
        if self._started:
            return
        self._started = True
        count = num_workers or self._max_workers
        for i in range(count):
            self._spawn_worker(i + 1)

    def resize_workers(self, new_count: int) -> None:
        new_count = max(1, new_count)
        current = len(self._workers)
        self._max_workers = new_count
        if not self._started or new_count <= current:
            return
        for i in range(current, new_count):
            self._spawn_worker(i + 1)

    def _spawn_worker(self, index: int) -> None:
        t = threading.Thread(target=self._worker_loop, name=f"DownloadWorker-{index}", daemon=True)
        t.start()
        self._workers.append(t)

    def shutdown(self) -> None:
        self._shutdown_event.set()
        for _ in self._workers:
            self._queue.put(None)

    # ------------------------------------------------------------------
    # Consumer
    # ------------------------------------------------------------------
    def _worker_loop(self) -> None:
        while True:
            task = self._queue.get()
            try:
                if task is None:
                    return
                if self._shutdown_event.is_set():
                    logger.info("Download cancelled on shutdown: task=%s", task.task_id)
                    task.status = TaskStatus.CANCELLED
                    self._notify(task)
                    continue

                # The task may have been cancelled while PENDING — checked as
                # soon as it is taken from the queue, so no download is started.
                if task.cancel_event.is_set():
                    logger.info("Download cancelled before start: task=%s", task.task_id)
                    task.status = TaskStatus.CANCELLED
                    self._notify(task)
                    continue

                self._process_task(task)
            finally:
                self._queue.task_done()

    def _process_task(self, task: DownloadTask) -> None:
        task.status = TaskStatus.RUNNING
        logger.info("Download started: task=%s", task.task_id)
        self._notify(task)

        def progress_callback(p: ProgressInfo) -> None:
            task.progress = p
            self._notify(task)

        try:
            provider = ProviderRegistry.resolve(
                task.url,
                cookie_source=task.cookie_source,
                cookie_file_path=task.cookie_file_path,
            )
            result_path = provider.download(
                url=task.url,
                output_dir=task.output_dir,
                media_format=task.media_format,
                quality_key=task.quality_key,
                progress_callback=progress_callback,
                filename_template=task.filename_template,
                embed_thumbnail=task.embed_thumbnail,
                audio_bitrate=task.audio_bitrate,
                concurrent_fragments=task.concurrent_fragments,
                status_messages=task.status_messages or {},
                cancel_event=task.cancel_event,
                pause_event=task.pause_event,
                download_subtitles=task.download_subtitles,
                subtitle_langs=task.subtitle_langs,
                speed_limit_kbps=task.speed_limit_kbps,
                trim_start=task.trim_start,
                trim_end=task.trim_end,
                sponsorblock=task.sponsorblock,
                embed_metadata=task.embed_metadata,
            )
            task.result_path = result_path
            task.status = TaskStatus.COMPLETED
            logger.info("Download completed: task=%s file=%s", task.task_id, result_path.name)
        except DownloadError as exc:
            if task.cancel_event.is_set():
                task.status = TaskStatus.CANCELLED
                logger.info("Download cancelled: task=%s", task.task_id)
            else:
                task.error = str(exc)
                task.error_key = getattr(exc, "key", None)
                task.error_params = dict(getattr(exc, "params", {}) or {})
                task.status = TaskStatus.FAILED
                # exc_info=True also writes the traceback. Since downloader.py
                # converts errors with "raise ... from exc", the traceback
                # contains yt-dlp's ORIGINAL error too (in the exception chain).
                logger.error(
                    "Download failed: task=%s platform=%s error=%s",
                    task.task_id, task.platform or "?", exc, exc_info=True,
                )
        except Exception as exc:
            if task.cancel_event.is_set():
                task.status = TaskStatus.CANCELLED
                logger.info("Download cancelled: task=%s", task.task_id)
            else:
                task.error = str(exc)
                task.error_key = "err_unexpected"
                task.error_params = {"message": str(exc)}
                task.status = TaskStatus.FAILED
                logger.exception(
                    "Unexpected error during download: task=%s platform=%s",
                    task.task_id, task.platform or "?",
                )

        self._notify(task)

    # ------------------------------------------------------------------
    # UI notification
    # ------------------------------------------------------------------
    def _notify(self, task: DownloadTask) -> None:
        self._dispatch(lambda: self._safe_dispatch(task))

    def _safe_dispatch(self, task: DownloadTask) -> None:
        try:
            self._on_task_update(task)
        except Exception:
            logger.exception("on_task_update callback error: task=%s", task.task_id)
