"""Tests for small pure helper functions.

Run from the project folder:  python -m unittest discover tests
(pytest also runs these if it is installed.)
"""

import tempfile
import unittest
from pathlib import Path

from core import downloader as dl
from core.providers import YouTubeProvider, _host
from core.downloader import parse_urls


class FormatHelpersTest(unittest.TestCase):
    def test_duration(self):
        self.assertEqual(dl._format_duration(5), "00:05")
        self.assertEqual(dl._format_duration(65), "01:05")
        self.assertEqual(dl._format_duration(3725), "01:02:05")

    def test_speed(self):
        self.assertEqual(dl._format_speed(None), "—")
        self.assertEqual(dl._format_speed(0), "—")
        self.assertEqual(dl._format_speed(512), "512 B/s")
        self.assertEqual(dl._format_speed(2_500), "2.5 KB/s")
        self.assertEqual(dl._format_speed(6_100_000), "6.1 MB/s")

    def test_eta(self):
        self.assertEqual(dl._format_eta(None), "—")
        self.assertEqual(dl._format_eta(11), "00:11")

    def test_count(self):
        self.assertEqual(dl.format_count(None), "—")
        self.assertEqual(dl.format_count(999), "999")
        self.assertEqual(dl.format_count(1_200), "1.2K")
        self.assertEqual(dl.format_count(5_400_000), "5.4M")
        self.assertEqual(dl.format_count(2_000_000_000), "2.0B")


class QualityParsingTest(unittest.TestCase):
    def test_video_height(self):
        self.assertEqual(dl._parse_quality_height("quality_720"), 720)
        self.assertEqual(dl._parse_quality_height("1080p"), 1080)
        self.assertIsNone(dl._parse_quality_height("something"))

    def test_audio_bitrate(self):
        self.assertEqual(dl._parse_audio_bitrate("audio_128"), "128")
        self.assertEqual(dl._parse_audio_bitrate("320 kbps"), "320")
        self.assertIsNone(dl._parse_audio_bitrate("audio_best"))

    def test_filename_label(self):
        self.assertEqual(dl._quality_label_for_filename("quality_720", "MP4"), "720p")
        self.assertEqual(dl._quality_label_for_filename("audio_128", "MP3"), "128k")
        self.assertEqual(dl._quality_label_for_filename("audio_best", "MP3"), "best")

    def test_format_string(self):
        self.assertEqual(dl._build_format_string("MP4", "quality_best"), "bestvideo+bestaudio/best")
        self.assertEqual(
            dl._build_format_string("MP4", "quality_720"),
            "bestvideo[height<=720]+bestaudio/best[height<=720]/best",
        )
        self.assertEqual(dl._build_format_string("MP3", "audio_best"), "bestaudio/best")
        self.assertEqual(dl._build_format_string("MP3", "audio_128"), "bestaudio[abr<=128]/bestaudio/best")


class UniquePathTest(unittest.TestCase):
    def test_adds_counter_when_file_exists(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "song.mp3"
            self.assertEqual(dl._make_unique_path(target), target)
            target.touch()
            self.assertEqual(dl._make_unique_path(target).name, "song (1).mp3")
            (Path(tmp) / "song (1).mp3").touch()
            self.assertEqual(dl._make_unique_path(target).name, "song (2).mp3")


class UrlHelpersTest(unittest.TestCase):
    def test_parse_urls(self):
        text = "https://a.com/1\nnot a link, https://b.com/2\nhttps://a.com/1"
        self.assertEqual(parse_urls(text), ["https://a.com/1", "https://b.com/2"])
        self.assertEqual(parse_urls(""), [])

    def test_host(self):
        self.assertEqual(_host("https://www.YouTube.com/watch?v=x"), "youtube.com")
        self.assertEqual(_host("not a url"), "")

    def test_youtube_matches(self):
        self.assertTrue(YouTubeProvider.matches("https://youtu.be/abc"))
        self.assertTrue(YouTubeProvider.matches("https://music.youtube.com/watch?v=abc"))
        self.assertFalse(YouTubeProvider.matches("https://vimeo.com/123"))


class SpotifyTest(unittest.TestCase):
    def test_links(self):
        from core.providers import ProviderRegistry, SpotifyProvider, YouTubeProvider
        from core.spotify import SpotifyTrack, is_spotify_url

        self.assertTrue(is_spotify_url("https://open.spotify.com/playlist/37i9dQZF1DXcBWIGoYBM5M?si=x"))
        self.assertTrue(is_spotify_url("https://open.spotify.com/intl-tr/album/4aawyAB9vmqN3uQ7FjRGTy"))
        self.assertTrue(is_spotify_url("spotify:track:4cOdK2wGLETKBW3PvgPWqT"))
        self.assertFalse(is_spotify_url("https://open.spotify.com/user/someone"))
        self.assertIsInstance(ProviderRegistry.resolve("https://open.spotify.com/track/4cOdK2wGLETKBW3PvgPWqT"), SpotifyProvider)
        track = SpotifyTrack("Song", "Artist", 200)
        self.assertEqual(track.search_url, "ytsearch1:Artist - Song audio")
        self.assertIsInstance(ProviderRegistry.resolve(track.search_url), YouTubeProvider)


class PageScanTest(unittest.TestCase):
    def test_find_media_links(self):
        from core.page_scan import find_media_links, page_title

        page = (
            '<html><title>Demo &amp; page</title><video src="/v/a.mp4"></video>'
            "<source src='b.webm?x=1'><img src=\"a.png\">"
            '<script>var c = "https:\\/\\/cdn.example.com\\/live\\/c.m3u8"; var d = "/v/a.mp4";</script></html>'
        )
        links = find_media_links(page, "https://site.example/dir/page")
        self.assertEqual(
            links,
            [
                "https://site.example/v/a.mp4",
                "https://site.example/dir/b.webm?x=1",
                "https://cdn.example.com/live/c.m3u8",
            ],
        )
        self.assertEqual(page_title(page), "Demo & page")


class LinkServerTest(unittest.TestCase):
    """desktop/link_server.py: only the extension may talk to the app."""

    PORT = 47299

    class FakeApp:
        def __init__(self):
            self.calls = []

        def ext_open(self, url):
            self.calls.append(("open", url))

        def ext_download(self, url, media_format, quality, ref=""):
            self.calls.append(("download", url, media_format, quality))
            return {"ok": True}

        def ext_status(self):
            return {"ok": True, "tasks": [{"id": "a", "status": "running"}]}

        def ext_action(self, action, task_id):
            self.calls.append(("action", action, task_id))
            return {"ok": True}

    def setUp(self):
        from desktop.link_server import LinkServer

        self.app = self.FakeApp()
        self.server = LinkServer(self.app, port=self.PORT)
        if not self.server.start():
            self.skipTest("test port is in use")

    def tearDown(self):
        self.server.stop()

    def request(self, path, body=None, headers=None):
        import json
        import urllib.error
        import urllib.request

        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(f"http://127.0.0.1:{self.PORT}{path}", data=data,
                                     headers={"X-NYXPULL": "1", **(headers or {})})
        try:
            with urllib.request.urlopen(req, timeout=5) as resp:
                return resp.status, json.loads(resp.read())
        except urllib.error.HTTPError as exc:
            return exc.code, None

    def test_status_and_actions(self):
        self.assertEqual(self.request("/status")[1]["tasks"][0]["id"], "a")
        self.assertEqual(self.request("/pull", {"url": "https://example.com/v", "mode": "download", "format": "MP3", "quality": "audio_best"})[0], 200)
        self.assertEqual(self.request("/pull", {"url": "https://example.com/p"})[0], 200)
        self.assertEqual(self.request("/action", {"action": "cancel", "id": "a"})[0], 200)
        self.assertEqual(self.app.calls, [("download", "https://example.com/v", "MP3", "audio_best"),
                                          ("open", "https://example.com/p"), ("action", "cancel", "a")])

    def test_rejects_web_pages_and_bad_links(self):
        self.assertEqual(self.request("/status", headers={"X-NYXPULL": "0"})[0], 404)
        self.assertEqual(self.request("/pull", {"url": "https://example.com"}, {"Origin": "https://evil.example"})[0], 403)
        self.assertEqual(self.request("/pull", {"url": "file:///C:/secret"})[0], 400)
        self.assertEqual(self.app.calls, [])


if __name__ == "__main__":
    unittest.main()
