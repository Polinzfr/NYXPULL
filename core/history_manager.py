"""Data layer module that manages the download history.

Same pattern as load_settings()/save_settings() in config.py: a separate
history.json file under the same CONFIG_DIR is used. This module doesn't
depend on the UI at all - ui.py creates a HistoryManager instance and uses it
by calling add_entry()/remove_entry()/list_entries().

NOTE: Cover images aren't downloaded and cached on the local disk; only the
thumbnail_url (a remote URL) is stored. This is a deliberate MVP decision.
"""

from __future__ import annotations

import json
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Optional

from core.config import CONFIG_DIR

HISTORY_FILE = CONFIG_DIR / "history.json"


@dataclass
class HistoryEntry:
    """A history record that represents a single completed download."""

    title: str
    platform: str
    file_path: str
    thumbnail_url: Optional[str] = None
    downloaded_at: str = field(default_factory=lambda: datetime.now().isoformat(timespec="seconds"))
    entry_id: str = field(default_factory=lambda: uuid.uuid4().hex)


class HistoryManager:
    """A simple CRUD manager that reads/writes the history.json file.

    Every call reads from disk and writes to disk, no in-memory cache is kept -
    so several HistoryManager instances (main window + history window)
    always see up-to-date data.
    """

    def __init__(self, history_file: Path = HISTORY_FILE) -> None:
        self._history_file = history_file

    def list_entries(self) -> list[HistoryEntry]:
        """Returns all history records, sorted from newest to oldest."""
        if not self._history_file.exists():
            return []

        try:
            raw = json.loads(self._history_file.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            return []

        known = {f.name for f in HistoryEntry.__dataclass_fields__.values()}  # type: ignore[attr-defined]
        entries: list[HistoryEntry] = []
        for item in raw:
            if not isinstance(item, dict):
                continue
            filtered = {k: v for k, v in item.items() if k in known}
            try:
                entries.append(HistoryEntry(**filtered))
            except TypeError:
                continue

        entries.sort(key=lambda e: e.downloaded_at, reverse=True)
        return entries

    def add_entry(self, entry: HistoryEntry) -> None:
        """Adds a new history record and rewrites the file."""
        entries = self.list_entries()
        entries.insert(0, entry)
        self._save(entries)

    def remove_entry(self, entry_id: str) -> None:
        """Removes the record with the given entry_id from the history (doesn't delete the file)."""
        entries = [e for e in self.list_entries() if e.entry_id != entry_id]
        self._save(entries)

    def _save(self, entries: list[HistoryEntry]) -> None:
        self._history_file.parent.mkdir(parents=True, exist_ok=True)
        self._history_file.write_text(
            json.dumps([asdict(e) for e in entries], indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
