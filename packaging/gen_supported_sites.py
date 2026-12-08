"""Writes web/supported-sites.json: the sites yt-dlp has a dedicated extractor for.

The web version (GitHub Pages) cannot run Python, so it answers
"is this site supported?" from this list. Re-run after updating yt-dlp:

    python packaging/gen_supported_sites.py

The domains are read from each extractor's URL pattern, so the list is a
close approximation, not an exact copy of yt-dlp's matching rules.
"""

from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path
from urllib.parse import urlparse

# The real extractor classes carry _TESTS; the lazy stand-ins do not.
os.environ.setdefault("YTDLP_NO_LAZY_EXTRACTORS", "1")

import yt_dlp  # noqa: E402
from yt_dlp.extractor import gen_extractor_classes  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
OUTPUT = ROOT / "web" / "supported-sites.json"

# A literal host in a regex: labels separated by escaped dots, e.g. "vimeo\.com".
_HOST_RE = re.compile(r"(?<![\w\\])((?:[a-z0-9][a-z0-9-]*\\\.)+[a-z]{2,12})(?![\w-])", re.IGNORECASE)
_SKIP_SUFFIXES = (".onion", ".i2p", ".php", ".html", ".htm", ".json", ".xml", ".mp4", ".m3u8", ".js", ".aspx", ".jsp", ".swf")
# "co.uk" alone is a public suffix, not a site (comes from patterns like "bbc\.co\.uk").
_SECOND_LEVEL = {"co", "com", "org", "net", "ac", "gov", "edu", "or", "ne", "go"}
# "(?:twitter|x)\.com": a simple alternation followed by an escaped dot.
_ALT_RE = re.compile(r"\(\?:([a-z0-9|-]+)\)((?:\\\.[a-z0-9-]+)+)", re.IGNORECASE)


def _patterns(extractor) -> list[str]:
    valid = getattr(extractor, "_VALID_URL", None)
    if not valid:
        return []
    return [valid] if isinstance(valid, str) else [p for p in valid if isinstance(p, str)]


def _test_urls(extractor) -> list[str]:
    tests = list(getattr(extractor, "_TESTS", None) or [])
    test = getattr(extractor, "_TEST", None)
    if test:
        tests.append(test)
    return [t["url"] for t in tests if isinstance(t, dict) and isinstance(t.get("url"), str)]


def _hosts(extractor) -> set[str]:
    hosts: set[str] = set()
    for pattern in _patterns(extractor):
        for match in _HOST_RE.finditer(pattern):
            hosts.add(match.group(1).replace("\\.", "."))
        for match in _ALT_RE.finditer(pattern):
            suffix = match.group(2).replace("\\.", ".")
            hosts.update(option + suffix for option in match.group(1).split("|") if option)
    # Real example links from yt-dlp's own tests catch hosts the pattern hides.
    for url in _test_urls(extractor):
        host = urlparse(url).hostname
        if host:
            hosts.add(host)
    return hosts


def _clean(host: str) -> str:
    host = host.lower().strip(".")
    if host.startswith("www."):
        host = host[4:]
    labels = host.split(".")
    if len(labels) < 2 or host.endswith(_SKIP_SUFFIXES) or not labels[-1].isalpha():
        return ""
    if len(labels) == 2 and labels[0] in _SECOND_LEVEL:
        return ""
    return host


def collect() -> dict[str, str]:
    sites: dict[str, str] = {}
    for extractor in gen_extractor_classes():
        name = getattr(extractor, "IE_NAME", "") or extractor.__name__
        if name.lower() == "generic" or not getattr(extractor, "_WORKING", True):
            continue
        for raw in sorted(_hosts(extractor)):
            host = _clean(raw)
            if host:
                # Keep the first (usually main) extractor name per host.
                sites.setdefault(host, name.split(":")[0])
    return dict(sorted(sites.items()))


def main() -> int:
    sites = collect()
    data = {"yt_dlp": yt_dlp.version.__version__, "count": len(sites), "sites": sites}
    OUTPUT.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"{len(sites)} hosts -> {OUTPUT.relative_to(ROOT)} (yt-dlp {data['yt_dlp']})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
