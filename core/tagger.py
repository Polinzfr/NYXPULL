"""Writes song tags and cover art into a finished audio file.

Used for Spotify songs: the audio comes from YouTube, so its own tags and
thumbnail are the video's. This replaces them with the song's title, artist,
album, year and the Spotify cover (core/spotify.py track_details).

Needs mutagen (installed with yt-dlp[default]). Without it, or for formats it
can't tag, the file is left as it is; tagging never fails a download.
"""

from __future__ import annotations

import base64
import logging
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)


def tag_file(path: Path, title: str = "", artist: str = "", album: str = "", year: str = "",
             cover: Optional[bytes] = None) -> bool:
    """Returns True when the tags were written."""
    try:
        import mutagen  # noqa: F401
    except ImportError:
        logger.info("mutagen is not installed; song tags were not written")
        return False
    suffix = Path(path).suffix.lower()
    try:
        if suffix == ".mp3":
            _tag_id3(path, title, artist, album, year, cover)
        elif suffix == ".wav":
            _tag_wav(path, title, artist, album, year, cover)
        elif suffix in (".m4a", ".mp4"):
            _tag_mp4(path, title, artist, album, year, cover)
        elif suffix == ".flac":
            _tag_flac(path, title, artist, album, year, cover)
        elif suffix in (".opus", ".ogg"):
            _tag_ogg(path, title, artist, album, year, cover)
        else:
            return False
    except Exception as exc:
        logger.warning("Song tags could not be written to %s: %r", Path(path).name, exc)
        return False
    return True


# ID3 is saved as version 2.3 with UTF-16 text, like yt-dlp/FFmpeg write it:
# Windows Explorer and many players don't show 2.4 tags or their cover.
def _id3_frames(tags, title, artist, album, year, cover) -> None:
    from mutagen.id3 import APIC, TALB, TDRC, TIT2, TPE1

    for key, frame, value in (("TIT2", TIT2, title), ("TPE1", TPE1, artist), ("TALB", TALB, album), ("TDRC", TDRC, year)):
        if value:
            tags.setall(key, [frame(encoding=1, text=value)])
    if cover:
        tags.delall("APIC")  # the YouTube thumbnail, if one was embedded
        tags.add(APIC(encoding=0, mime="image/jpeg", type=3, desc="Album cover", data=cover))


def _tag_id3(path, title, artist, album, year, cover) -> None:
    from mutagen.id3 import ID3, ID3NoHeaderError

    try:
        tags = ID3(path)
    except ID3NoHeaderError:
        tags = ID3()
    _id3_frames(tags, title, artist, album, year, cover)
    tags.save(path, v2_version=3)


def _tag_wav(path, title, artist, album, year, cover) -> None:
    from mutagen.wave import WAVE

    audio = WAVE(path)
    if audio.tags is None:
        audio.add_tags()
    _id3_frames(audio.tags, title, artist, album, year, cover)
    audio.save(v2_version=3)


def _tag_mp4(path, title, artist, album, year, cover) -> None:
    from mutagen.mp4 import MP4, MP4Cover

    audio = MP4(path)
    for key, value in (("\xa9nam", title), ("\xa9ART", artist), ("\xa9alb", album), ("\xa9day", year)):
        if value:
            audio[key] = [value]
    if cover:
        audio["covr"] = [MP4Cover(cover, imageformat=MP4Cover.FORMAT_JPEG)]
    audio.save()


def _picture(cover: bytes):
    from mutagen.flac import Picture

    picture = Picture()
    picture.type = 3
    picture.mime = "image/jpeg"
    picture.desc = "Cover"
    picture.data = cover
    return picture


def _vorbis(audio, title, artist, album, year) -> None:
    for key, value in (("title", title), ("artist", artist), ("album", album), ("date", year)):
        if value:
            audio[key] = [value]


def _tag_flac(path, title, artist, album, year, cover) -> None:
    from mutagen.flac import FLAC

    audio = FLAC(path)
    _vorbis(audio, title, artist, album, year)
    if cover:
        audio.clear_pictures()
        audio.add_picture(_picture(cover))
    audio.save()


def _tag_ogg(path, title, artist, album, year, cover) -> None:
    import mutagen

    audio = mutagen.File(path)
    if audio is None:
        raise ValueError("unknown Ogg file")
    if audio.tags is None:
        audio.add_tags()
    _vorbis(audio, title, artist, album, year)
    if cover:
        audio["metadata_block_picture"] = [base64.b64encode(_picture(cover).write()).decode("ascii")]
    audio.save()
