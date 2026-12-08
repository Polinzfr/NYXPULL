"""Tests for the newer download options (pure functions only, no network)."""

import tempfile
import unittest
from pathlib import Path

from core import downloader as dl
from core import queue_store
from core.task_queue import DownloadTask


class TimestampTest(unittest.TestCase):
    def test_parse(self):
        self.assertEqual(dl.parse_timestamp("90"), 90)
        self.assertEqual(dl.parse_timestamp("1:30"), 90)
        self.assertEqual(dl.parse_timestamp("01:01:30"), 3690)
        self.assertIsNone(dl.parse_timestamp(""))
        self.assertIsNone(dl.parse_timestamp("abc"))

    def test_ranges(self):
        self.assertIsNone(dl._build_download_ranges(None, None))
        self.assertIsNotNone(dl._build_download_ranges(5, 10))
        self.assertIsNotNone(dl._build_download_ranges(None, 10))
        with self.assertRaises(dl.DownloadError):
            dl._build_download_ranges(10, 5)


class FilenameTemplateTest(unittest.TestCase):
    def test_to_outtmpl(self):
        self.assertEqual(dl.template_to_outtmpl("{title} - {channel}"), "%(title)s - %(uploader)s")
        self.assertEqual(dl.template_to_outtmpl("%(title)s"), "%(title)s")
        self.assertEqual(dl.template_to_outtmpl(""), "%(title)s")
        self.assertEqual(dl.template_to_outtmpl("no tokens"), "%(title)s")
        self.assertNotIn("/", dl.template_to_outtmpl("a/{title}"))

    def test_round_trip(self):
        self.assertEqual(dl.outtmpl_to_template(dl.template_to_outtmpl("{date} {title}")), "{date} {title}")

    def test_best_uses_real_height(self):
        info = {"title": "X", "height": 2160, "ext": "webm", "id": "a"}
        out = dl._build_unique_outtmpl(Path("."), info, "%(title)s", "MP4", "quality_best", {"MP4": "mp4"})
        self.assertTrue(out.startswith("X_2160p"))


class PostprocessorTest(unittest.TestCase):
    def test_default_adds_nothing(self):
        self.assertEqual(dl._sponsorblock_and_metadata_postprocessors([], "off", False), [])

    def test_remove(self):
        keys = [pp["key"] for pp in dl._sponsorblock_and_metadata_postprocessors([], "remove", False)]
        self.assertEqual(keys, ["SponsorBlock", "ModifyChapters"])

    def test_mark_writes_chapters(self):
        keys = [pp["key"] for pp in dl._sponsorblock_and_metadata_postprocessors([], "mark", False)]
        self.assertEqual(keys, ["SponsorBlock", "ModifyChapters", "FFmpegMetadata"])

    def test_metadata_only(self):
        pps = dl._sponsorblock_and_metadata_postprocessors([], "off", True)
        self.assertEqual(pps[0]["key"], "FFmpegMetadata")
        self.assertTrue(pps[0]["add_metadata"])


class QueueStoreTest(unittest.TestCase):
    def test_save_and_load(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "queue.json"
            task = DownloadTask(url="https://youtu.be/x", media_format="MP3", quality_key="audio_128",
                                output_dir=Path(tmp), trim_start=5.0, sponsorblock="remove")
            queue_store.save([task], path)
            jobs = queue_store.load(path)
            self.assertEqual(len(jobs), 1)
            restored = DownloadTask(**jobs[0])
            self.assertEqual(restored.url, task.url)
            self.assertEqual(restored.trim_start, 5.0)
            self.assertEqual(restored.sponsorblock, "remove")
            queue_store.save([], path)
            self.assertFalse(path.exists())

    def test_broken_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "queue.json"
            path.write_text("not json", encoding="utf-8")
            self.assertEqual(queue_store.load(path), [])


class TranslationsTest(unittest.TestCase):
    def test_all_languages_have_the_same_keys(self):
        from core.i18n import TRANSLATIONS
        english = set(TRANSLATIONS["en"])
        for lang in ("tr", "de", "es"):
            self.assertEqual(set(TRANSLATIONS[lang]) ^ english, set(), lang)


if __name__ == "__main__":
    unittest.main()
