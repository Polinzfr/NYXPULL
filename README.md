🌍 **Language:** [English](README.md) | [Türkçe](README.tr.md)

<p align="center"><img src="docs/logo.png" alt="NYXPULL logo" width="112"></p>

# NYXPULL

**Pull anything.** A free, open-source desktop app that downloads video and audio from YouTube, TikTok, Instagram, X and 1000+ other sites supported by yt-dlp, and converts them with FFmpeg.

![NYXPULL: paste a link and pick what you get](docs/screenshots/pull-en.png)

<details>
<summary>More screenshots</summary>

| Orbit (downloads) | Archive |
|---|---|
| ![Download queue with live progress](docs/screenshots/orbit-en.png) | ![Downloaded files](docs/screenshots/archive-en.png) |

![Browser extension panel](docs/screenshots/extension-en.png)

</details>

---

## Features

- **One link box** — Paste a link, drop it on the window, or paste several links at once
- **Video or audio** — MP4, MKV, WEBM, AVI · MP3, M4A, WAV, FLAC, OPUS
- **Any quality** — Best available (the file name shows the real height, e.g. `_2160p`), 4K, 1440p, 1080p … 144p; audio up to 320 kbps
- **Trim** — Download only a part of a video (from / to, `mm:ss`)
- **SponsorBlock** — Keep, mark (as chapters) or skip sponsor segments on YouTube (off by default)
- **Chapters and tags** — Write chapters, title, artist and description into the file
- **Playlists** — Pick the videos you want from a checklist
- **Spotify** — Paste a public Spotify song, album or playlist link and pick songs from the list; each song is found on YouTube and downloaded from there (Spotify's own audio is DRM-protected and isn't touched), then gets the Spotify title, artist, album, year and cover. Playlists: first 100 songs
- **Video finder** — On a page no extractor knows, NYXPULL scans the page for embedded players (Dailymotion, YouTube, Vimeo) and video/audio files (`.mp4`, `.m3u8`, `.mp3` …) and lists them for you to pick
- **Browser extension** — Download the page you're on without leaving the browser: pick video or audio, format and quality, see videos found on the page and follow downloads live; see [Browser extension](#browser-extension)
- **Queue ("Orbit")** — Several downloads at once, pause / resume / cancel / retry each one, with stages shown (downloading → merging → done)
- **Queue survives restarts** — Unfinished downloads come back when you reopen the app
- **Archive** — Your finished downloads with thumbnails: open, show in folder, search
- **File name template** — e.g. `{title} - {channel}`, with a live preview
- **Clipboard watch** — Copy a video link and the app offers to pull it (Windows, off by default)
- **Login and cookies** — Use your browser session or a `cookies.txt` file for age-restricted, private or Instagram content, with clear guidance when Chrome / Edge / Brave lock their cookies
- **Engine updates** — Checks for a newer yt-dlp on start and updates it with one click
- **Sounds** — Pick a Windows sound or your own `.wav` / `.mp3` for finished and failed downloads, with volume and a test button
- **Close button** — Asks whether to keep running in the system tray or quit (with an "always ask" box); change it any time in Settings
- **System tray** — The tray icon stays there while NYXPULL runs. Its menu shows how many downloads are running and can download the link on your clipboard, pause or resume everything, open the download folder, Archive or Settings, and switch sounds or clipboard watching on and off
- **Guided tour** — On first start a short tour walks through the menus; replay it from Settings
- **Subtitles, speed limit**
- **Four languages** — English, Türkçe, Deutsch, Español; the first start follows your system language
- **Private** — No data is collected. The app only connects to the links you give it, to PyPI when it checks for engine updates, and to SponsorBlock if you turn that on. The extension receiver listens on `127.0.0.1` only
- **Logs** — `logs/app.log` and `logs/error.log`, rotated daily, kept for 14 days

### Web version

The same interface runs on GitHub Pages. Browsers can't fetch videos from other sites, so the web version can't download from YouTube and the like, but it can:

- tell you whether a site is supported (from yt-dlp's list of about 3,700 sites),
- download direct file links,
- **Lab** — convert (MP4, WEBM, MP3, WAV) or trim a file from your computer inside the browser. The file never leaves your device.

---

## System Requirements

| Requirement | Minimum |
|-------------|---------|
| Operating system | Windows 10 or 11 (macOS and Linux are not tested regularly) |
| Python (when running from source) | 3.12+ |
| FFmpeg | Must be in the system PATH |
| Node.js (optional) | Faster, more reliable YouTube downloads |
| Microsoft Edge WebView2 | Built into Windows 10/11 |

---

## Installation

**Option A: the Windows app** — Download `NYXPULL.exe` from [Releases](https://github.com/Polinzfr/NYXPULL/releases) and install FFmpeg (below). No Python needed.

**Option B: from source**

```bash
git clone https://github.com/Polinzfr/NYXPULL.git
cd NYXPULL
pip install -r requirements.txt
```

**Install FFmpeg** (needed for merging and converting):

```bash
# Windows
winget install Gyan.FFmpeg

# macOS (Homebrew)
brew install ffmpeg

# Linux (Debian/Ubuntu)
sudo apt update && sudo apt install ffmpeg
```

Check it with `ffmpeg -version`. On Windows, close and reopen your terminal after installing.

---

## Usage

```bash
python main.py            # new interface
python main.py --legacy   # the classic interface
```

1. **Pull** — paste a link (or drop it on the portal) and press **PULL**
2. Choose video or audio, the format and the quality; optionally **Trim**, **Sponsors**, **Chapters + tags**, **Subtitles**
3. Press **DOWNLOAD** (for a playlist, tick the videos first); you can press it again with other options
4. Follow the downloads in **Orbit**; finished files are in **Archive**
5. **Settings** has the save folder, file name template, cookies, clipboard watch and engine updates

---

## Browser extension

The `extension/` folder is a browser extension for Chrome, Edge, Brave and Firefox (121+). It isn't in the extension stores yet; load it yourself:

- **Chrome / Edge / Brave:** open `chrome://extensions` (or `edge://extensions`), turn on **Developer mode**, press **Load unpacked** and choose the `extension` folder.
- **Firefox:** open `about:debugging#/runtime/this-firefox`, press **Load Temporary Add-on** and choose `extension/manifest.json` (it stays until Firefox restarts).

With NYXPULL open, click the NYXPULL icon in the toolbar (or press **Alt+Shift+Y**). The panel shows:

- **This page** — choose Video or Audio, the format and quality (remembered for next time), then **Download** (added straight to the queue; the app stays in the background, and a notification tells you when the file is ready) or **Open in app** (the app comes forward and shows the link, e.g. to pick songs from a playlist).
- **On this page** — videos and audio files found on the page, including embedded YouTube, Vimeo and Dailymotion players, each with its own download button.
- **Downloads** — the app's download list with live progress; cancel, open a finished file or show it in its folder.

Right-click a page, link or video and use the **NYXPULL** menu: **Open in NYXPULL**, **Download video now** or **Download audio now** (with the format chosen last in the panel). **Alt+Shift+M** opens the current page in the app. Shortcuts can be changed at `chrome://extensions/shortcuts` (Firefox: Add-ons › ⚙ › Manage Extension Shortcuts). The **?** button in the panel shows a short tour, and the language can be chosen at the bottom of the panel. Browsers don't let extensions add items to the address-bar menu, and some players (like YouTube's) show their own menu on right-click; use the panel or a shortcut there.

The app talks to the extension only on this computer (`127.0.0.1:47251`) and only with the extension, never with web pages; you can turn it off in **Settings › Accept pages from the browser extension**.

---

## Building the .exe

```bash
pip install pyinstaller
python packaging/build_exe.py
```

The result is `dist/NYXPULL.exe`. FFmpeg is not bundled.

After updating yt-dlp, refresh the web version's supported-site list with `python packaging/gen_supported_sites.py`. `python packaging/screenshots.py` remakes the README screenshots from the real interface with demo data (needs Playwright).

---

## Project Structure

```
NYXPULL/
├── main.py              # Entry point (new interface; --legacy for the classic one)
├── core/                # Application logic, no user interface
│   ├── downloader.py    # yt-dlp and FFmpeg
│   ├── providers.py     # Platform-specific settings, cookies
│   ├── task_queue.py    # Download queue
│   ├── queue_store.py   # Keeps unfinished downloads across restarts
│   ├── config.py        # Settings
│   ├── i18n.py          # Translations (reads web/i18n/*.json)
│   ├── page_scan.py     # Finds video/audio files on pages yt-dlp doesn't know
│   ├── spotify.py       # Reads the songs of a Spotify link (found on YouTube)
│   ├── history_manager.py, update_checker.py, sound_notifier.py, system.py
├── desktop/             # Desktop window (pywebview), the Python ⇄ JavaScript bridge, extension receiver
├── web/                 # The interface (HTML, CSS, JS), translations, Lab (lab.js, vendor/)
├── extension/           # Browser extension (Chrome, Edge, Firefox)
├── legacy/              # The classic CustomTkinter interface
├── packaging/           # .exe build script, extension icons, README screenshots, supported-site list generator
├── tests/               # Unit tests: python -m unittest discover tests
├── requirements.txt
├── README.md / README.tr.md
└── LICENSE
```

---

## Tech Stack

| Layer | Technology |
|-------|------------|
| Interface | HTML, CSS, JavaScript in [pywebview](https://pywebview.flowrl.com/) (WebView2 on Windows) |
| Downloading | [yt-dlp](https://github.com/yt-dlp/yt-dlp) with `yt-dlp-ejs` |
| Conversion | [FFmpeg](https://ffmpeg.org/) (system) |
| Sponsor segments | [SponsorBlock](https://sponsor.ajay.app/) via yt-dlp (opt-in) |
| Lab (web) | [Mediabunny](https://mediabunny.dev/) (MPL-2.0, bundled in `web/vendor/`) |
| Classic interface | [CustomTkinter](https://github.com/TomSchimansky/CustomTkinter) |
| Imaging | [Pillow](https://python-pillow.org/) |
| Optional | [curl_cffi](https://github.com/yifeikong/curl_cffi), [pystray](https://github.com/moses-palmer/pystray), [pygame](https://www.pygame.org/), [tkinterdnd2](https://github.com/pmgagne/tkinterdnd2) |

---

## Contributing

1. Fork the repository
2. Create a feature branch (`git checkout -b feature/new-feature`)
3. Commit your changes
4. Open a Pull Request

---

## License

MIT, see [LICENSE](LICENSE).

---

## Disclaimer

Only download content you have the legal right to download. Respect the terms of service of the platforms and the rights of copyright holders.
