"""Writes the browser extension icons (extension/icons/icon{16,32,48,128}.png)
from the logo in desktop/logo.py. Run after changing the logo:

    python packaging/make_icons.py
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from desktop.logo import draw_logo  # noqa: E402


def main() -> None:
    folder = ROOT / "extension" / "icons"
    folder.mkdir(parents=True, exist_ok=True)
    for size in (16, 32, 48, 128):
        draw_logo(size).save(folder / f"icon{size}.png", optimize=True)
        print(f"icon{size}.png")


if __name__ == "__main__":
    main()
