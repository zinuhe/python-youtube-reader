"""The video id inside a YouTube link."""

import re
from urllib.parse import parse_qs, urlsplit

_ID = re.compile(r"^[A-Za-z0-9_-]{11}$")
_HOSTS = {"youtube.com", "m.youtube.com", "music.youtube.com", "youtube-nocookie.com"}
_PATH_PREFIXES = ("shorts", "embed", "live", "v")
_BAD_LINK = "El link no parece ser de un video de YouTube."


def parse_video_id(url: str) -> str:
    """The 11-character id of the video a link points to; ValueError (in Spanish) if none."""
    parts = urlsplit(url.strip())
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise ValueError("El link debe empezar con http:// o https://")
    host = parts.hostname.lower().removeprefix("www.")
    segments = [s for s in parts.path.split("/") if s]
    candidate: str | None = None
    if host == "youtu.be":
        candidate = segments[0] if segments else None
    elif host in _HOSTS:
        if segments == ["watch"]:
            values = parse_qs(parts.query).get("v")
            candidate = values[0] if values else None
        elif len(segments) == 2 and segments[0] in _PATH_PREFIXES:
            candidate = segments[1]
    if candidate is None or not _ID.match(candidate):
        raise ValueError(_BAD_LINK)
    return candidate
