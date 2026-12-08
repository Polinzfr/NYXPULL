"""Small local receiver for the NYXPULL browser extension (extension/).

The extension talks to the running app:

    GET  /ping     -> {"app": "NYXPULL"}
    GET  /status   -> {"tasks": [...]}  the download list, for the popup
    POST /pull     {"url", "mode": "open"|"download", "format"?, "quality"?, "ref"?}
                   "ref" is the extension's own id for the request; /status
                   returns {"refs": {ref: task id or "opened"}} so it can tell
                   the user when that download is done
                   "open" shows the link in the app (the default);
                   "download" adds it to the queue with the given format
    POST /action   {"action": "show"|"folder"|"cancel"|"open_file"|"show_file", "id"?}

Safety:
- Listens on 127.0.0.1 only; other computers cannot reach it.
- A request must carry the "X-NYXPULL: 1" header. Ordinary web pages cannot
  add that header to a request to another address without a CORS preflight,
  which this server never approves, so a random website cannot push links
  into the app. Browser extensions with host permission can.
- Only http(s) links are accepted, and files are saved only to the folder
  chosen in the app's Settings. A download starts only when the user picks
  "Download" in the extension.
"""

from __future__ import annotations

import json
import logging
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Optional, Protocol

logger = logging.getLogger(__name__)

HOST = "127.0.0.1"
PORT = 47251
HEADER = "X-NYXPULL"
MAX_BODY = 16 * 1024


class ExtensionApp(Protocol):
    """What the receiver needs from the app (desktop/bridge.py Api)."""

    def ext_open(self, url: str) -> None: ...
    def ext_download(self, url: str, media_format: str, quality: str, ref: str = "") -> dict: ...
    def ext_status(self) -> dict: ...
    def ext_action(self, action: str, task_id: str) -> dict: ...


class _Handler(BaseHTTPRequestHandler):
    server_version = "NYXPULL"
    app: Any = None

    def log_message(self, fmt: str, *args) -> None:  # silence default stderr logging
        logger.debug("link server: " + fmt, *args)

    def _reply(self, code: int, data: dict) -> None:
        body = json.dumps(data).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _allowed(self) -> bool:
        if self.headers.get(HEADER) != "1":
            return False
        origin = self.headers.get("Origin") or ""
        # Extensions send their own origin (or none); websites send theirs.
        return origin == "" or origin.startswith(("chrome-extension://", "moz-extension://", "extension://"))

    def do_OPTIONS(self) -> None:  # noqa: N802 - never approve a preflight
        self._reply(403, {"ok": False})

    def do_GET(self) -> None:  # noqa: N802
        path = self.path.rstrip("/")
        if not self._allowed() or path not in ("/ping", "/status"):
            self._reply(404, {"ok": False})
        elif path == "/ping":
            self._reply(200, {"ok": True, "app": "NYXPULL"})
        else:
            self._call(lambda: type(self).app.ext_status())

    def _body(self) -> Optional[dict]:
        try:
            length = min(int(self.headers.get("Content-Length") or 0), MAX_BODY)
            data = json.loads(self.rfile.read(length) or b"{}")
        except (ValueError, json.JSONDecodeError):
            return None
        return data if isinstance(data, dict) else None

    def _call(self, fn) -> None:
        try:
            result = fn()
        except Exception as exc:
            logger.error("Browser extension request could not be handled: %r", exc)
            self._reply(500, {"ok": False})
            return
        self._reply(200, result if isinstance(result, dict) else {"ok": True})

    def do_POST(self) -> None:  # noqa: N802
        path = self.path.rstrip("/")
        if path not in ("/pull", "/action") or not self._allowed():
            self._reply(403, {"ok": False})
            return
        data = self._body()
        if data is None:
            self._reply(400, {"ok": False})
            return
        app = type(self).app
        if path == "/action":
            action, task_id = str(data.get("action") or ""), str(data.get("id") or "")
            self._call(lambda: app.ext_action(action, task_id))
            return
        url = str(data.get("url") or "").strip()
        if not url.startswith(("http://", "https://")) or len(url) > 4096:
            self._reply(400, {"ok": False})
            return
        if data.get("mode") == "download":
            fmt, quality = str(data.get("format") or ""), str(data.get("quality") or "")
            ref = str(data.get("ref") or "")[:64]
            self._call(lambda: app.ext_download(url, fmt, quality, ref))
        else:
            self._call(lambda: app.ext_open(url))


class LinkServer:
    """Starts/stops the receiver on a background thread."""

    def __init__(self, app: ExtensionApp, port: int = PORT) -> None:
        self._app = app
        self._port = port
        self._server: Optional[ThreadingHTTPServer] = None

    @property
    def running(self) -> bool:
        return self._server is not None

    def start(self) -> bool:
        if self._server is not None:
            return True
        handler = type("NyxHandler", (_Handler,), {"app": self._app})
        try:
            self._server = ThreadingHTTPServer((HOST, self._port), handler)
        except OSError as exc:  # port in use (e.g. a second copy of the app)
            logger.warning("Browser extension receiver could not start on port %d: %r", self._port, exc)
            self._server = None
            return False
        self._server.daemon_threads = True
        threading.Thread(target=self._server.serve_forever, name="LinkServer", daemon=True).start()
        logger.info("Browser extension receiver listening on %s:%d", HOST, self._port)
        return True

    def stop(self) -> None:
        server, self._server = self._server, None
        if server is not None:
            server.shutdown()
            server.server_close()
