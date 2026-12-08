"""Spotify links: reads the track list and finds each song on YouTube.

Spotify's own audio is DRM-protected and is never downloaded. Instead, the
public embed page of a track / album / playlist (the same page Spotify gives
websites to embed a player) is read once for song titles and artists. Each
song becomes a YouTube search ("ytsearch1:Artist - Title audio"); the match
is resolved and downloaded by yt-dlp like any YouTube link.

Limits: only public content; the embed page lists at most the first ~100
songs of a playlist. No login, no API key, nothing is sent to Spotify except
the page request itself.
"""

from __future__ import annotations

import json
import logging
import re
import urllib.request
from dataclasses import dataclass
from typing import Optional

logger = logging.getLogger(__name__)

# open.spotify.com/{intl-xx/}{track|album|playlist}/{id}, also spotify:track:id
_URL_RE = re.compile(
    r"(?:https?://open\.spotify\.com/(?:intl-[a-z-]+/)?(?:embed/)?|spotify:)(track|album|playlist)[/:]([A-Za-z0-9]{10,32})",
    re.IGNORECASE,
)
_NEXT_DATA_RE = re.compile(r'<script id="__NEXT_DATA__" type="application/json">(.*?)</script>', re.DOTALL)
_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0 Safari/537.36"
)
SEARCH_PREFIX = "ytsearch1:"


@dataclass
class SpotifyTrack:
    title: str
    artists: str
    duration: Optional[int]  # seconds
    track_id: str = ""
    album: str = ""  # known only when the link is an album

    @property
    def name(self) -> str:
        """"Artist - Title", used as the display title and the file name."""
        return f"{self.artists} - {self.title}" if self.artists else self.title

    @property
    def tags(self) -> dict:
        """What core/tagger.py writes into the finished file (see track_details)."""
        return {"spotify_id": self.track_id, "title": self.title, "artist": self.artists, "album": self.album}

    @property
    def search_url(self) -> str:
        # "audio" steers the search towards the song rather than a music video.
        return f"{SEARCH_PREFIX}{self.name} audio"


@dataclass
class SpotifyList:
    kind: str  # track | album | playlist
    title: str
    owner: str
    cover_url: str
    tracks: list[SpotifyTrack]


def is_spotify_url(url: str) -> bool:
    return bool(_URL_RE.search(url or ""))


def _clean(text: object) -> str:
    # Spotify separates several artists with "," + no-break space.
    return re.sub(r"\s+", " ", str(text or "").replace("\xa0", " ")).strip()


def _cover(entity: dict) -> str:
    images = (entity.get("coverArt") or {}).get("sources") or entity.get("images") or []
    if not images:
        visual = (entity.get("visualIdentity") or {}).get("image") or []
        images = visual
    best = max(images, key=lambda i: i.get("width") or i.get("maxWidth") or 0, default=None)
    return (best or {}).get("url", "")


def _embed_entity(kind: str, item_id: str, timeout: float = 15) -> dict:
    request = urllib.request.Request(
        f"https://open.spotify.com/embed/{kind}/{item_id}",
        headers={"User-Agent": _USER_AGENT, "Accept-Language": "en"},
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        page = response.read().decode("utf-8", errors="replace")
    data = _NEXT_DATA_RE.search(page)
    if not data:
        raise ValueError("Spotify embed page has no data (private, removed or changed)")
    try:
        return json.loads(data.group(1))["props"]["pageProps"]["state"]["data"]["entity"]
    except (KeyError, TypeError, json.JSONDecodeError) as exc:
        raise ValueError(f"Spotify embed data changed: {exc!r}") from exc


def track_details(track_id: str, timeout: float = 15) -> tuple[Optional[bytes], str]:
    """Returns (cover JPEG bytes, release year) for one song; (None, "") if unavailable."""
    if not re.fullmatch(r"[A-Za-z0-9]{10,32}", track_id or ""):
        return None, ""
    try:
        entity = _embed_entity("track", track_id, timeout)
    except Exception as exc:
        logger.info("Spotify song details could not be read: %r", exc)
        return None, ""
    year = str((entity.get("releaseDate") or {}).get("isoString") or "")[:4]
    cover_url = _cover(entity)
    cover = None
    if cover_url.startswith("https://"):
        try:
            request = urllib.request.Request(cover_url, headers={"User-Agent": _USER_AGENT})
            with urllib.request.urlopen(request, timeout=timeout) as response:
                cover = response.read(5 * 1024 * 1024)
        except Exception as exc:
            logger.info("Spotify cover could not be downloaded: %r", exc)
    return cover, year


def fetch(url: str, timeout: float = 15) -> SpotifyList:
    """Reads the embed page. Raises ValueError if it can't be read or parsed."""
    match = _URL_RE.search(url or "")
    if not match:
        raise ValueError("not a Spotify track, album or playlist link")
    kind, item_id = match.group(1).lower(), match.group(2)
    entity = _embed_entity(kind, item_id, timeout)

    title = _clean(entity.get("name") or entity.get("title"))
    owner = _clean(entity.get("subtitle") or (entity.get("artists") or [{}])[0].get("name", ""))
    if kind == "track":
        artists = ", ".join(_clean(a.get("name")) for a in entity.get("artists") or [] if a.get("name")) or owner
        duration = entity.get("duration")
        tracks = [SpotifyTrack(title, artists, int(duration / 1000) if duration else None, track_id=item_id)]
    else:
        tracks = []
        for item in entity.get("trackList") or []:
            name = _clean(item.get("title"))
            if not name:
                continue
            duration = item.get("duration")
            track_id = str(item.get("uri") or "").rsplit(":", 1)[-1]
            tracks.append(SpotifyTrack(name, _clean(item.get("subtitle")), int(duration / 1000) if duration else None,
                                       track_id=track_id, album=title if kind == "album" else ""))
    if not tracks:
        raise ValueError("Spotify list is empty")
    logger.info("Spotify %s read: %d track(s)", kind, len(tracks))
    return SpotifyList(kind=kind, title=title or "Spotify", owner=owner, cover_url=_cover(entity), tracks=tracks)
