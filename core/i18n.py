"""UI translations (Turkish, English, German, Spanish)."""

from __future__ import annotations

import json
import logging
from typing import Any, Optional

from core.config import RESOURCE_DIR

logger = logging.getLogger(__name__)

# Translations live in web/i18n/<lang>.json so that the Python code and the
# HTML interface read the same texts. Add a new key to all four files.
I18N_DIR = RESOURCE_DIR / "web" / "i18n"
LANGUAGES = ("en", "tr", "de", "es")


def _load_translations() -> dict[str, dict[str, str]]:
    """Reads every language file; a missing or broken file becomes empty
    (its texts then fall back to English) instead of stopping the app."""
    result: dict[str, dict[str, str]] = {}
    for lang in LANGUAGES:
        try:
            result[lang] = json.loads((I18N_DIR / f"{lang}.json").read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            logger.error("Could not read translations for %s: %r", lang, exc)
            result[lang] = {}
    return result


TRANSLATIONS: dict[str, dict[str, str]] = _load_translations()

# Language used when the requested one doesn't exist, and as the fallback for
# keys missing from a language.
DEFAULT_LANGUAGE = "en"

VIDEO_QUALITY_KEYS = [
    "quality_best",
    "quality_2160",
    "quality_1440",
    "quality_1080",
    "quality_720",
    "quality_480",
    "quality_360",
    "quality_240",
    "quality_144",
]

# "Best" first, then the bitrates from high to low (the order shown in the menus).
AUDIO_QUALITY_KEYS = [
    "audio_best",
    "audio_320",
    "audio_256",
    "audio_192",
    "audio_128",
    "audio_64",
    "audio_32",
]

VIDEO_FORMATS = ["MP4", "MKV", "WEBM", "AVI"]
AUDIO_FORMATS = ["MP3", "M4A", "WAV", "FLAC", "OPUS"]


class I18n:
    """Text provider for the selected language."""

    def __init__(self, language: str = DEFAULT_LANGUAGE) -> None:
        self.language = language if language in TRANSLATIONS else DEFAULT_LANGUAGE

    def t(self, key: str, **kwargs: Any) -> str:
        text = TRANSLATIONS[self.language].get(key, TRANSLATIONS[DEFAULT_LANGUAGE].get(key, key))
        if kwargs:
            return text.format(**kwargs)
        return text

    def error_message(
        self, key: Optional[str], params: Optional[dict] = None, fallback: str = ""
    ) -> str:
        """Returns a translated error text for an "err_*" key.

        Falls back to `fallback` (normally the English str(exc)) when there is
        no key or the key is unknown, so it is always safe to call.
        """
        if key and key in TRANSLATIONS[DEFAULT_LANGUAGE]:
            try:
                return self.t(key, **(params or {}))
            except (KeyError, IndexError, ValueError):
                return fallback
        return fallback

    def exception_message(self, exc: BaseException) -> str:
        """Translated message for a downloader.DownloadError (or any exception)."""
        return self.error_message(getattr(exc, "key", None), getattr(exc, "params", None), str(exc))

    def video_quality_options(self) -> list[str]:
        return [self.t(key) for key in VIDEO_QUALITY_KEYS]

    def audio_quality_options(self) -> list[str]:
        return [self.t(key) for key in AUDIO_QUALITY_KEYS]

    def quality_key_from_label(self, label: str) -> str:
        for key in VIDEO_QUALITY_KEYS + AUDIO_QUALITY_KEYS:
            if self.t(key) == label:
                return key
        return "quality_best"

    def quality_label_from_key(self, key: str) -> str:
        return self.t(key)

    @staticmethod
    def is_best_quality_label(label: str) -> bool:
        """True if `label` is the "Best" quality label in ANY language.

        Menu labels are translated, so code must not compare them against a
        single hardcoded string.
        """
        best_keys = ("quality_best", "audio_best")
        return any(
            label == texts.get(key) for texts in TRANSLATIONS.values() for key in best_keys
        )

    def audio_key_from_label(self, label: str) -> str:
        """Maps an audio quality label (current language) back to its key."""
        for key in AUDIO_QUALITY_KEYS:
            if self.t(key) == label:
                return key
        return "audio_320"
