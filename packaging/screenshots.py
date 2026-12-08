"""Makes the README screenshots (docs/screenshots/*.png) from the real
interface (web/, extension/) with made-up demo data, so no personal folder
names, history or downloads end up in the pictures.

Needs Playwright with Chromium (python -m pip install playwright, then
python -m playwright install chromium). Run from the project folder:

    python packaging/screenshots.py
"""

from __future__ import annotations

import functools
import http.server
import json
import shutil
import sys
import tempfile
import threading
import time
from dataclasses import asdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core.config import AppSettings  # noqa: E402
from core.i18n import AUDIO_FORMATS, AUDIO_QUALITY_KEYS, VIDEO_FORMATS, VIDEO_QUALITY_KEYS  # noqa: E402
from desktop.logo import draw_logo  # noqa: E402

OUT = ROOT / "docs" / "screenshots"
PORT = 47370
LANGS = ("en", "tr")


def _thumbs(folder: Path) -> None:
    """Abstract demo thumbnails (no real video frames)."""
    from PIL import Image, ImageDraw, ImageFilter

    palettes = [((58, 22, 110), (255, 92, 122)), ((12, 40, 90), (61, 220, 151)), ((70, 20, 60), (255, 197, 107)),
                ((20, 16, 50), (157, 107, 255)), ((10, 50, 70), (201, 179, 255))]
    for i, (a, b) in enumerate(palettes):
        img = Image.new("RGB", (640, 360), a)
        draw = ImageDraw.Draw(img)
        for k in range(7):
            x = 60 + k * 85
            draw.ellipse((x, 90 + (k % 3) * 40, x + 160, 250 + (k % 3) * 40), fill=tuple(int(a[c] + (b[c] - a[c]) * k / 6) for c in range(3)))
        img = img.filter(ImageFilter.GaussianBlur(18))
        logo = draw_logo(110, background=False)
        img.paste(logo, (265, 125), logo)
        img.save(folder / f"thumb{i}.jpg", quality=88)


def _stub(settings: dict) -> str:
    """window.pywebview.api with demo answers, injected before app.js runs."""
    tasks = [
        {"id": "t1", "title": "Night Drive - Synthwave Mix", "platform": "YouTube", "format": "MP4", "quality": "quality_1080",
         "status": "running", "percent": 64.0, "speed": "8.4 MiB/s", "eta": "00:07", "stage": "", "thumbnail": "/demo/thumb0.jpg"},
        {"id": "t2", "title": "City Lights Timelapse", "platform": "Vimeo", "format": "MP4", "quality": "quality_best",
         "status": "running", "percent": 23.0, "speed": "5.1 MiB/s", "eta": "00:31", "stage": "", "thumbnail": "/demo/thumb1.jpg"},
        {"id": "t3", "title": "Morning Coffee Lo-Fi", "platform": "Spotify", "format": "MP3", "quality": "audio_320",
         "status": "completed", "percent": 100, "speed": "", "eta": "", "stage": "", "thumbnail": "/demo/thumb2.jpg",
         "file": "C:/Users/you/Downloads/Morning Coffee Lo-Fi.mp3"},
        {"id": "t4", "title": "Ocean Waves 10 Hours", "platform": "YouTube", "format": "MP3", "quality": "audio_best",
         "status": "pending", "percent": 0, "speed": "", "eta": "", "stage": "", "thumbnail": "/demo/thumb3.jpg"},
    ]
    for task in tasks:
        task.update({"url": "https://example.com/" + task["id"], "error": None, "error_key": None, "error_params": {}, "trim": False})
    history = [
        {"entry_id": f"h{i}", "title": title, "platform": platform, "file_path": f"C:/Users/you/Downloads/{title}.{ext}",
         "thumbnail_url": f"/demo/thumb{i % 5}.jpg", "downloaded_at": f"2026-12-0{8 - i}T1{i}:15:00", "exists": True}
        for i, (title, platform, ext) in enumerate([
            ("Morning Coffee Lo-Fi", "Spotify", "mp3"), ("Mountain Trail Drone Shot", "Vimeo", "mp4"),
            ("Street Food Tour", "YouTube", "mp4"), ("Rain on the Window", "SoundCloud", "mp3"), ("Skate Park Clip", "TikTok", "mp4")])
    ]
    state = {
        "app": "NYXPULL", "desktop": True, "settings": settings, "engine": "2026.11.30", "ffmpeg": True, "node": True,
        "clipboard_supported": True, "tray_supported": True, "frozen": True,
        "system_sounds": [{"name": "Windows Notify", "path": "C:/Windows/Media/Windows Notify.wav"}],
        "formats": {"video": VIDEO_FORMATS, "audio": AUDIO_FORMATS},
        "qualities": {"video": VIDEO_QUALITY_KEYS, "audio": AUDIO_QUALITY_KEYS},
        "filename_tokens": ["title", "uploader", "upload_date", "id", "resolution"], "tasks": tasks, "releases_url": "",
    }
    answers = {"get_state": state, "history": history, "check_update": {"available": False}, "save_settings": {"ok": True, "settings": settings}}
    return """
    (() => {
      const answers = %s;
      const api = new Proxy({}, { get: (_, name) => async () => (name in answers ? answers[name] : { ok: true }) });
      window.pywebview = { api };
    })();
    """ % json.dumps(answers)


def _extension_shots(p) -> None:
    """The extension panel, with the app's answers faked (nothing reaches a running app)."""
    status = {"ok": True, "refs": {}, "tasks": [
        {"id": "a", "title": "Morning Coffee Lo-Fi", "platform": "Spotify", "format": "MP3", "status": "completed", "percent": 100, "speed": "", "eta": "", "file": "x"},
        {"id": "b", "title": "Night Drive - Synthwave Mix", "platform": "YouTube", "format": "MP4", "status": "running", "percent": 64, "speed": "8.4 MiB/s", "eta": "00:07", "file": None}]}
    ext = str(ROOT / "extension")
    for lang in LANGS:
        ctx = p.chromium.launch_persistent_context(tempfile.mkdtemp(), headless=True, channel="chromium",
                                                   args=[f"--disable-extensions-except={ext}", f"--load-extension={ext}", f"--lang={lang}"],
                                                   viewport={"width": 380, "height": 560}, device_scale_factor=2)
        ctx.route("http://127.0.0.1:47251/**", lambda route: route.fulfill(
            json=status if route.request.url.endswith("/status") else {"ok": True, "app": "NYXPULL"}))
        worker = ctx.service_workers[0] if ctx.service_workers else ctx.wait_for_event("serviceworker")
        page = ctx.new_page()
        page.goto(f"chrome-extension://{worker.url.split('/')[2]}/popup.html")
        page.evaluate("ext.storage.local.set({ tourDone: true })")
        page.reload()
        time.sleep(1.5)
        page.evaluate("""() => { document.querySelector('#page-title').textContent = 'Night Drive - Synthwave Mix';
          document.querySelector('#page-host').textContent = 'www.youtube.com'; document.querySelector('#fav').hidden = true;
          document.querySelector('#found-empty').hidden = true; document.querySelector('#found-count').textContent = '(1)';
          document.querySelector('#found').replaceChildren(h('li', {}, h('div', { class: 't ellipsis' }, 'Night Drive - Synthwave Mix'),
            h('div', { class: 's ellipsis' }, 'www.youtube.com'),
            h('div', { class: 'btns' }, h('button', { type: 'button' }, '↓'), h('button', { type: 'button' }, '↗')))); }""")
        page.screenshot(path=str(OUT / f"extension-{lang}.png"), full_page=True)
        ctx.close()


def main() -> None:
    from playwright.sync_api import sync_playwright

    OUT.mkdir(parents=True, exist_ok=True)
    site = Path(tempfile.mkdtemp())
    shutil.copytree(ROOT / "web", site, dirs_exist_ok=True)
    (site / "demo").mkdir()
    _thumbs(site / "demo")
    class Quiet(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *args) -> None:
            pass

    handler = functools.partial(Quiet, directory=str(site))
    server = http.server.ThreadingHTTPServer(("127.0.0.1", PORT), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()

    try:
        with sync_playwright() as p:
            browser = p.chromium.launch()
            for lang in LANGS:
                settings = asdict(AppSettings())
                settings.update(language=lang, output_dir="C:\\Users\\you\\Downloads", tour_done=True, filename_template="{title}")
                page = browser.new_page(viewport={"width": 1280, "height": 800}, device_scale_factor=1,
                                        user_agent="Mozilla/5.0 NYXPULLDesktop")
                page.add_init_script(_stub(settings))
                page.goto(f"http://127.0.0.1:{PORT}/index.html")
                page.wait_for_selector("#app:not([hidden])", timeout=20000)
                time.sleep(1.5)
                page.evaluate("setView('pull'); $('#link').value = 'https://www.youtube.com/watch?v=…'")
                time.sleep(1.2)
                page.screenshot(path=str(OUT / f"pull-{lang}.png"))
                page.evaluate("setView('orbit')")
                time.sleep(1.2)
                page.screenshot(path=str(OUT / f"orbit-{lang}.png"))
                page.evaluate("setView('archive')")
                time.sleep(1.2)
                page.screenshot(path=str(OUT / f"archive-{lang}.png"))
                page.close()
            browser.close()
            _extension_shots(p)
    finally:
        server.shutdown()
        shutil.rmtree(site, ignore_errors=True)
    for path in sorted(OUT.glob("*.png")):
        print(path.relative_to(ROOT))


if __name__ == "__main__":
    main()
