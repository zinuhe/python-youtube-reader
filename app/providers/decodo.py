"""Decodo's YouTube templates: the video's metadata and its transcript.

Two requests per video, both billed by Decodo when answered: ``youtube_metadata`` (title,
description, counts, which subtitle languages exist) and ``youtube_subtitles`` (the transcript).
Decodo has no comments template, so without a transcript the summary falls back to the title and
description only, and says so. Field names come from Decodo's documentation and were checked
against real answers (``tests/fixtures/decodo_*.json``).
"""

import re
from collections.abc import Mapping

from app.config import Provider
from app.decodo import DecodoClient
from app.errors import SourceError
from app.models import VideoContent, VideoInfo
from app.providers.base import VideoProvider
from app.providers.google import WATCH_URL
from app.usage import UsageLedger

_PREFERRED_LANGUAGES = ("es", "en")
_UPLOADED = "uploader_provided"
_GENERATED = "auto_generated"
_NO_TRANSCRIPT = "Este video no tiene transcripción; el resumen sale del título y la descripción."
_NO_COMMENTS = "Decodo no entrega comentarios."


def _number(value: object) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _text(value: object) -> str | None:
    return value if isinstance(value, str) and value else None


def format_seconds(seconds: object) -> str | None:
    """``213`` -> ``"3:33"``; ``3723`` -> ``"1:02:03"``; None when it is not a number."""
    total = _number(seconds)
    if total is None or total < 0:
        return None
    hours, rest = divmod(total, 3600)
    minutes, secs = divmod(rest, 60)
    return f"{hours}:{minutes:02d}:{secs:02d}" if hours else f"{minutes}:{secs:02d}"


def _date(value: object) -> str | None:
    """``"20250423"`` -> ``"2025-04-23"``."""
    text = _text(value)
    if text and re.fullmatch(r"\d{8}", text):
        return f"{text[:4]}-{text[4:6]}-{text[6:]}"
    return text


def _thumbnail(thumbnails: object) -> str | None:
    """The smallest https thumbnail at least 300 px wide, else the widest one."""
    options: list[tuple[int, str]] = []
    for item in thumbnails if isinstance(thumbnails, list) else []:
        url = item.get("url") if isinstance(item, dict) else None
        width = item.get("width") if isinstance(item, dict) else None
        if isinstance(url, str) and url.startswith("https://"):
            options.append((width if isinstance(width, int) else 0, url))
    if not options:
        return None
    wide = sorted(o for o in options if o[0] >= 300)
    return wide[0][1] if wide else max(options)[1]


def _languages(meta: Mapping[str, object], key: str) -> list[str]:
    values = meta.get(key)
    return [v for v in values if isinstance(v, str)] if isinstance(values, list) else []


def _pick(languages: list[str]) -> str | None:
    for wanted in _PREFERRED_LANGUAGES:
        if wanted in languages:
            return wanted
    return languages[0] if languages else None


def parse_metadata(video_id: str, content: object) -> tuple[VideoInfo, Mapping[str, object]]:
    """The video's info and the raw metadata (for the subtitle languages)."""
    meta = content.get("results") if isinstance(content, dict) else None
    if meta is None and isinstance(content, dict):
        meta = content
    if not isinstance(meta, dict) or not _text(meta.get("title")):
        raise SourceError("decodo", "video not found (it may be private or removed)")
    info = VideoInfo(
        id=video_id,
        title=str(meta["title"]),
        channel=_text(meta.get("uploader")) or _text(meta.get("channel")) or "?",
        url=WATCH_URL + video_id,
        description=_text(meta.get("description")) or "",
        published=_date(meta.get("upload_date")),
        views=_number(meta.get("view_count")),
        likes=_number(meta.get("like_count")),
        comment_count=_number(meta.get("comment_count")),
        duration=format_seconds(meta.get("duration")),
        thumbnail_url=_thumbnail(meta.get("thumbnails")),
    )
    return info, meta


def subtitle_request(video_id: str, meta: Mapping[str, object]) -> dict[str, object] | None:
    """The ``youtube_subtitles`` body for the best track the metadata lists; None if none.

    Tracks the uploader wrote come before the automatic ones; Spanish, then English, then the
    first language listed.
    """
    body: dict[str, object] = {"target": "youtube_subtitles", "query": video_id}
    for origin, key in (
        (_UPLOADED, "user_subtitle_languages"),
        (_GENERATED, "generated_subtitle_languages"),
    ):
        language = _pick(_languages(meta, key))
        if language:
            return {**body, "subtitle_origin": origin, "language_code": language}
    if meta.get("is_transcript_available") is False:
        return None
    return body


def parse_transcript(content: object, language: str | None = None) -> str | None:
    """The transcript text in a ``youtube_subtitles`` answer; None when it has no words."""
    if isinstance(content, dict) and isinstance(content.get("results"), dict):
        content = content["results"]
    if not isinstance(content, dict):
        return None
    for origin in (_UPLOADED, _GENERATED):
        tracks = content.get(origin)
        if not isinstance(tracks, dict) or not tracks:
            continue
        track = tracks.get(language) if language in tracks else next(iter(tracks.values()))
        text = _track_text(track)
        if text:
            return text
    return None


def _track_text(track: object) -> str | None:
    # The segments of one event are pieces of the same line (automatic tracks split words and
    # carry their own spaces), but one event ends where the next begins with no space between.
    events = track.get("events") if isinstance(track, dict) else None
    lines: list[str] = []
    for event in events if isinstance(events, list) else []:
        segs = event.get("segs") if isinstance(event, dict) else None
        pieces = [
            seg["utf8"]
            for seg in (segs if isinstance(segs, list) else [])
            if isinstance(seg, dict) and isinstance(seg.get("utf8"), str)
        ]
        lines.append("".join(pieces))
    text = " ".join(" ".join(lines).split())
    return text or None


class DecodoProvider(VideoProvider):
    name = Provider.DECODO
    unit = "peticiones"

    def __init__(self, decodo: DecodoClient, ledger: UsageLedger) -> None:
        super().__init__(ledger)
        self._decodo = decodo

    async def read(self, video_id: str) -> VideoContent:
        info, meta = parse_metadata(
            video_id, await self._decodo.scrape({"target": "youtube_metadata", "query": video_id})
        )
        spent = 1
        notes: list[str] = []
        complete = True
        transcript: str | None = None
        request = subtitle_request(video_id, meta)
        if request is None:
            notes.append(_NO_TRANSCRIPT)
        else:
            try:
                content = await self._decodo.scrape(request)
                spent += 1
                language = request.get("language_code")
                transcript = parse_transcript(
                    content, language if isinstance(language, str) else None
                )
            except SourceError as error:
                complete = False
                notes.append(f"No se pudo leer la transcripción ({error.message}).")
            else:
                if transcript is None:
                    notes.append(_NO_TRANSCRIPT)
        if transcript is None:
            notes.append(_NO_COMMENTS)
        return VideoContent(
            provider=self.name,
            info=info,
            transcript=transcript,
            spent=spent,
            complete=complete,
            notes=notes,
        )
