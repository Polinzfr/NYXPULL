"""Keeps unfinished downloads on disk so they come back after a restart."""

from __future__ import annotations

import json
import logging
from pathlib import Path

from core.config import CONFIG_DIR

logger = logging.getLogger(__name__)

QUEUE_FILE = CONFIG_DIR / "queue.json"

# DownloadTask fields that describe the job (not its runtime state).
_SAVED_FIELDS = (
    "url", "media_format", "quality_key", "audio_bitrate", "filename_template",
    "embed_thumbnail", "concurrent_fragments", "display_title", "platform",
    "thumbnail_url", "cookie_source", "cookie_file_path", "download_subtitles",
    "subtitle_langs", "speed_limit_kbps", "trim_start", "trim_end",
    "sponsorblock", "embed_metadata", "tags",
)


def save(tasks: list, queue_file: Path = QUEUE_FILE) -> None:
    """Writes the given (unfinished) tasks; an empty list removes the file."""
    try:
        if not tasks:
            queue_file.unlink(missing_ok=True)
            return
        items = []
        for task in tasks:
            item = {name: getattr(task, name, None) for name in _SAVED_FIELDS}
            item["output_dir"] = str(task.output_dir)
            items.append(item)
        queue_file.parent.mkdir(parents=True, exist_ok=True)
        queue_file.write_text(json.dumps(items, indent=2, ensure_ascii=False), encoding="utf-8")
    except OSError as exc:
        logger.error("Could not save the download queue: %r", exc)


def load(queue_file: Path = QUEUE_FILE) -> list[dict]:
    """Returns the saved jobs as keyword dicts for DownloadTask (unknown keys dropped)."""
    try:
        raw = json.loads(queue_file.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return []
    except (OSError, ValueError) as exc:
        logger.error("Could not read the saved download queue: %r", exc)
        return []
    allowed = set(_SAVED_FIELDS) | {"output_dir"}
    jobs = []
    for item in raw if isinstance(raw, list) else []:
        if isinstance(item, dict) and item.get("url"):
            job = {k: v for k, v in item.items() if k in allowed and v is not None}
            job["output_dir"] = Path(job.get("output_dir") or Path.home() / "Downloads")
            jobs.append(job)
    return jobs
