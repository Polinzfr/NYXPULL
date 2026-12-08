"""Builds the Windows app: dist/NYXPULL.exe (one file, no console window).

Run from the project folder:

    python -m pip install pyinstaller
    python packaging/build_exe.py

FFmpeg is not bundled (see README); the .exe uses the one on PATH.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BUILD = ROOT / "build"
ICON = BUILD / "nyxpull.ico"


def make_icon() -> None:
    """Draws the app icon from desktop/logo.py so no binary file has to live in the repo."""
    sys.path.insert(0, str(ROOT))
    from desktop.logo import save_ico

    BUILD.mkdir(exist_ok=True)
    save_ico(ICON)


def main() -> int:
    make_icon()
    sep = ";" if sys.platform == "win32" else ":"
    args = [
        sys.executable, "-m", "PyInstaller", str(ROOT / "main.py"),
        "--name", "NYXPULL",
        "--onefile",
        "--windowed",
        "--noconfirm",
        "--clean",
        "--icon", str(ICON),
        "--distpath", str(ROOT / "dist"),
        "--workpath", str(BUILD / "work"),
        "--specpath", str(BUILD),
        "--add-data", f"{ROOT / 'web'}{sep}web",
        # yt-dlp loads its site extractors and the YouTube JS solver lazily.
        "--collect-submodules", "yt_dlp",
        "--collect-data", "yt_dlp_ejs",
        "--collect-all", "webview",
        # The classic interface stays available with --legacy.
        "--collect-data", "customtkinter",
        "--exclude-module", "pytest",
    ]
    print("Running:", " ".join(args))
    result = subprocess.run(args, cwd=ROOT)
    if result.returncode == 0:
        exe = ROOT / "dist" / ("NYXPULL.exe" if sys.platform == "win32" else "NYXPULL")
        print(f"\nDone: {exe} ({exe.stat().st_size / 1e6:.1f} MB)")
    return result.returncode


if __name__ == "__main__":
    sys.exit(main())
