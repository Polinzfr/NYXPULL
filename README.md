🌍 **Language:** [English](README.md) | [Türkçe](README.tr.md)

# Media Downloader

A modern, modular, open-source desktop application for **downloading and converting media**. It lets you download video or audio from YouTube and hundreds of other sites supported by yt-dlp (YouTube, TikTok, Instagram, Twitter/X and more), with conversion to MP4, MP3 and WAV.

![Application Screenshot](docs/screenshot(en).png)

---

## Features

- **Link analysis** — Title, duration and thumbnail preview
- **Multi-platform support** — YouTube, TikTok, Instagram, Twitter/X and any other site supported by yt-dlp
- **Playlist support** — Bulk download from a selectable (checkbox) list with thumbnails
- **Drag and drop** — Start downloads by dropping one or more links anywhere on the window
- **Multiple formats** — MP4 (video), MP3 and WAV (audio)
- **Quality selection** — Best available, 1080p, 720p and 320 kbps audio
- **Queue-based downloads** — Multiple simultaneous downloads (adjustable concurrency)
- **Cancel / Pause-Resume** — Every download (single items or each video inside a playlist) can be cancelled, or paused and resumed, individually
- **Speed limiting** — Optional download speed limit in KB/s
- **Subtitle download** — Download subtitles as `.srt` in the languages you choose
- **Download history** — List of completed downloads with platform, title and thumbnail; show in folder and delete from history
- **Multi-language support** — Turkish, English, German, Spanish (i18n)
- **Sound notifications** — Customizable sound on download success/failure (Windows system sounds or your own file)
- **System tray** — Minimize to the tray when the window is closed, tray notifications, and an exit confirmation while downloads are active
- **Cookie / session support** — Automatically use browser cookies for content that requires login, or point to a cookies.txt file
- **Folder picker** — Freely choose the download location
- **Background processing** — Responsive, non-freezing UI thanks to threading
- **Live progress** — Progress bar, speed and remaining time indicators
- **Dark / light mode** — Follows the system theme or manual selection
- **Update check** — Version check for yt-dlp
- **Error handling** — Clear messages for network issues, invalid links and missing FFmpeg
- **File logging** — Application events are written to `logs/app.log` and errors (with full details) to `logs/error.log`; files rotate daily and the last 14 days are kept

---

## System Requirements

| Requirement | Minimum |
|-------------|---------|
| Python | 3.10+ |
| FFmpeg | Must be available in the system PATH |
| Operating System | Windows, macOS, Linux |

---

## Installation

**1. Download the project and install the Python dependencies:**

```bash
git clone https://github.com/Polinzfr/Video-Downloader.git
cd Video-Downloader
pip install -r requirements.txt
```

**2. Install FFmpeg** (required for audio/video conversion; `requirements.txt` only installs Python packages, so FFmpeg has to be installed separately):

```bash
# Windows
winget install Gyan.FFmpeg

# macOS (Homebrew)
brew install ffmpeg

# Linux (Debian/Ubuntu)
sudo apt update && sudo apt install ffmpeg
```

You can verify the installation with `ffmpeg -version`. On Windows, close and reopen your terminal after installing.

---

## Usage

```bash
python main.py
```

1. Paste the media link or drag and drop it onto the window
2. Click **Analyze**
3. If it's a playlist, select the videos you want to download
4. Choose the format and quality
5. Choose the save folder
6. Click **Start Download** — during the download you can pause/resume or cancel each row individually
7. View your past downloads with the 📜 button in the top bar
8. If you close the window (when enabled in Settings), the app minimizes to the system tray and downloads continue in the background

---

## Project Structure

```
Video-Downloader/
├── main.py               # Application entry point
├── ui.py                 # CustomTkinter interface
├── downloader.py         # yt-dlp and FFmpeg business logic
├── providers.py          # Platform-specific download settings (YouTube/TikTok/Instagram/Twitter/generic)
├── task_queue.py         # Producer-Consumer download queue
├── config.py             # Persistent application settings
├── i18n.py               # Multi-language support (tr/en/de/es)
├── history_manager.py    # Download history (JSON persistence)
├── history_dialog.py     # Download History window
├── batch_dialog.py       # Playlist bulk-selection window
├── settings_dialog.py    # Settings window
├── sound_notifier.py     # Sound notification module
├── update_checker.py     # yt-dlp update check
├── cookies/              # User cookie files (not included in git)
├── logs/                 # Log files (created at runtime, not included in git)
├── docs/                 # Screenshots and documentation
├── requirements.txt      # Python dependencies
├── .gitignore
├── README.md             # English documentation
└── README.tr.md          # Turkish documentation
```

---

## Tech Stack

| Layer | Technology |
|-------|------------|
| UI | [CustomTkinter](https://github.com/TomSchimansky/CustomTkinter) |
| Downloading | [yt-dlp](https://github.com/yt-dlp/yt-dlp) |
| Conversion | [FFmpeg](https://ffmpeg.org/) (system) |
| Imaging | [Pillow](https://python-pillow.org/) |
| TLS/HTTP2 impersonation (optional) | [curl_cffi](https://github.com/yifeikong/curl_cffi) |
| Audio (optional) | [pygame](https://www.pygame.org/) |
| Drag and drop (optional) | [tkinterdnd2](https://github.com/pmgagne/tkinterdnd2) |
| System tray (optional) | [pystray](https://github.com/moses-palmer/pystray) |

---

## Contributing

1. Fork the repository
2. Create a feature branch (`git checkout -b feature/new-feature`)
3. Commit your changes
4. Open a Pull Request

---

## License

This project is shared as open source. You can add your own license in the `LICENSE` file.

---

## Disclaimer

This tool should only be used for content you have the legal right to download. Please respect the terms of service of the platforms and the rights of copyright holders.
