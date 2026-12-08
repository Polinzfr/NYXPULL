"""Finds media files on a web page that yt-dlp does not recognize.

yt-dlp's own generic extractor already handles <video> tags, og:video and
common players. When even that fails ("Unsupported URL"), this module reads
the page's HTML once and collects direct links to video/audio files
(.mp4, .webm, .m3u8, .mp3 ...) found in tags, attributes or inline scripts.
Each found link is then handled by yt-dlp like any direct file link.

Only the page the user gave is requested; nothing is sent anywhere else.
"""

from __future__ import annotations

import html
import logging
import re
import urllib.parse
import urllib.request
from typing import Optional

logger = logging.getLogger(__name__)

MEDIA_EXTENSIONS = ("mp4", "m4v", "webm", "mov", "mkv", "m3u8", "mpd", "mp3", "m4a", "aac", "ogg", "oga", "opus", "wav", "flac")

# Absolute or relative links ending in a media extension (query string allowed).
# Matches inside attributes (src="...") and inside script strings ("...").
_MEDIA_RE = re.compile(
    r"""(?<=["'(=])(?P<url>[^\s"'<>()]+?\.(?:"""
    + "|".join(MEDIA_EXTENSIONS)
    + r""")(?:\?[^\s"'<>()]*)?)(?=["'\s<>)]|$)""",
    re.IGNORECASE,
)
_TITLE_RE = re.compile(r"<title[^>]*>(.*?)</title>", re.IGNORECASE | re.DOTALL)
_BASE_RE = re.compile(r"""<base[^>]+href=["']([^"']+)["']""", re.IGNORECASE)

# Players a page builds with JavaScript (so yt-dlp's generic extractor can't
# see them) but whose video id is in the page: id -> the player's own page,
# which yt-dlp supports.
_EMBED_PATTERNS = [
    (re.compile(r"""dailymotion\.createPlayer\([^)]*?video\s*:\s*["']([a-z0-9]{5,10})["']""", re.I | re.S), "https://www.dailymotion.com/video/{}"),
    (re.compile(r"""dailymotion\.com/(?:embed/)?video/([a-z0-9]{5,10})""", re.I), "https://www.dailymotion.com/video/{}"),
    (re.compile(r"""geo\.dailymotion\.com/player(?:/[a-z0-9]+)?\.html\?[^"'<>]*?video=([a-z0-9]{5,10})""", re.I), "https://www.dailymotion.com/video/{}"),
    (re.compile(r"""youtube(?:-nocookie)?\.com/embed/([A-Za-z0-9_-]{11})"""), "https://www.youtube.com/watch?v={}"),
    (re.compile(r"""player\.vimeo\.com/video/(\d{6,12})"""), "https://vimeo.com/{}"),
]

MAX_PAGE_BYTES = 5 * 1024 * 1024  # Larger "pages" are not HTML worth scanning.
MAX_RESULTS = 50
_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0 Safari/537.36"
)


def fetch_page(url: str, timeout: float = 15) -> tuple[str, str]:
    """Returns (html_text, final_url). Raises on network errors."""
    request = urllib.request.Request(url, headers={"User-Agent": _USER_AGENT, "Accept": "text/html,*/*"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        content_type = response.headers.get("Content-Type", "")
        if "html" not in content_type and "text" not in content_type:
            return "", response.geturl()
        raw = response.read(MAX_PAGE_BYTES)
        charset = response.headers.get_content_charset() or "utf-8"
        return raw.decode(charset, errors="replace"), response.geturl()


def find_media_links(page_html: str, page_url: str) -> list[str]:
    """Returns unique absolute media URLs found in the HTML, in page order."""
    base_match = _BASE_RE.search(page_html)
    base_url = urllib.parse.urljoin(page_url, base_match.group(1)) if base_match else page_url

    # Script strings often escape slashes ("https:\/\/cdn...\/a.mp4").
    text = html.unescape(page_html).replace("\\/", "/")

    found: list[str] = []
    seen: set[str] = set()
    for match in _MEDIA_RE.finditer(text):
        candidate = match.group("url").strip()
        if not candidate or candidate.startswith("data:"):
            continue
        absolute = urllib.parse.urljoin(base_url, candidate)
        parsed = urllib.parse.urlparse(absolute)
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            continue
        if absolute in seen:
            continue
        seen.add(absolute)
        found.append(absolute)
        if len(found) >= MAX_RESULTS:
            break
    return found


def find_embedded_players(page_html: str) -> list[str]:
    """Returns supported player pages (Dailymotion, YouTube, Vimeo) embedded in the HTML."""
    text = html.unescape(page_html or "").replace("\\/", "/")
    found: list[str] = []
    for pattern, template in _EMBED_PATTERNS:
        for match in pattern.finditer(text):
            url = template.format(match.group(1))
            if url not in found:
                found.append(url)
    return found[:MAX_RESULTS]


def page_title(page_html: str) -> str:
    match = _TITLE_RE.search(page_html or "")
    if not match:
        return ""
    return re.sub(r"\s+", " ", html.unescape(match.group(1))).strip()


def file_label(url: str) -> str:
    """A readable name for a media link: its file name without the query."""
    path = urllib.parse.urlparse(url).path
    name = urllib.parse.unquote(path.rsplit("/", 1)[-1]) or url
    return name


def scan(url: str) -> tuple[str, list[str]]:
    """Fetches the page and returns (page_title, media_links).

    Returns ("", []) when the page cannot be read; the caller then keeps
    the original "unsupported link" error.
    """
    try:
        page_html, final_url = fetch_page(url)
    except Exception as exc:
        logger.info("Page scan could not read %s: %s", urllib.parse.urlparse(url).netloc, exc)
        return "", []
    if not page_html:
        return "", []
    links = find_embedded_players(page_html)
    links += [link for link in find_media_links(page_html, final_url) if link not in links]
    logger.info("Page scan found %d media link(s) on %s", len(links), urllib.parse.urlparse(final_url).netloc)
    return page_title(page_html), links


def is_unsupported_error(exc: Optional[BaseException]) -> bool:
    message = str(exc or "").lower()
    return "unsupported url" in message
