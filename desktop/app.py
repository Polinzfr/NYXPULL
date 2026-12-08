"""Opens the NYXPULL window: web/index.html with the Python bridge attached."""

from __future__ import annotations

import logging

from core.config import RESOURCE_DIR
from desktop.bridge import APP_NAME, Api

logger = logging.getLogger(__name__)

WEB_ENTRY = RESOURCE_DIR / "web" / "index.html"

# web/app.js looks for this marker to know it runs inside the app and should
# wait for the Python bridge; in a normal browser it starts at once.
DESKTOP_MARKER = "NYXPULLDesktop"
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    f"(KHTML, like Gecko) Chrome/130.0 Safari/537.36 {DESKTOP_MARKER}"
)


def run_app() -> None:
    import webview  # optional at import time: main.py falls back to the old UI

    api = Api()
    window = webview.create_window(
        APP_NAME,
        url=str(WEB_ENTRY),
        js_api=api,
        width=1280,
        height=820,
        min_size=(960, 640),
        background_color="#06040A",
        text_select=False,
    )
    api._attach(window)
    window.events.loaded += api._on_ready
    window.events.closing += api._on_closing
    try:
        webview.start(debug=False, user_agent=USER_AGENT)
    finally:
        api._shutdown()
