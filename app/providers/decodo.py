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
from app.models import Chapter, Cue, VideoContent, VideoInfo
from app.providers.base import VideoProvider
from app.providers.google import WATCH_URL
from app.usage import UsageLedger

_PREFERRED_LANGUAGES = ("es", "en")
_UPLOADED = "uploader_provided"
_GENERATED = "auto_generated"
_NO_TRANSCRIPT = (
    "This video has no transcript; the summary comes from the title and the description."
)
_NO_COMMENTS = "Decodo does not return comments."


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


def _chapters(value: object) -> list[Chapter]:
    """The uploader's chapters (``[{"start_time": 0, "title": "Intro"}, ...]``), in order."""
    chapters: list[Chapter] = []
    for item in value if isinstance(value, list) else []:
        start = item.get("start_time") if isinstance(item, dict) else None
        title = _text(item.get("title")) if isinstance(item, dict) else None
        if isinstance(start, int | float) and not isinstance(start, bool) and start >= 0 and title:
            chapters.append(Chapter(start=int(start), title=title))
    chapters.sort(key=lambda c: c.start)
    # One "chapter" is the whole video: it says nothing about how the video is divided.
    return chapters if len(chapters) > 1 else []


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
        chapters=_chapters(meta.get("chapters")),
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


def parse_cues(content: object, language: str | None = None) -> list[Cue]:
    """The caption lines of a ``youtube_subtitles`` answer with their start; [] without words."""
    if isinstance(content, dict) and isinstance(content.get("results"), dict):
        content = content["results"]
    if not isinstance(content, dict):
        return []
    for origin in (_UPLOADED, _GENERATED):
        tracks = content.get(origin)
        if not isinstance(tracks, dict) or not tracks:
            continue
        track = tracks.get(language) if language in tracks else next(iter(tracks.values()))
        cues = _track_cues(track)
        if cues:
            return cues
    return []


def parse_transcript(content: object, language: str | None = None) -> str | None:
    """The transcript text in a ``youtube_subtitles`` answer; None when it has no words."""
    return transcript_text(parse_cues(content, language))


def transcript_text(cues: list[Cue]) -> str | None:
    return " ".join(cue.text for cue in cues) or None


def _track_cues(track: object) -> list[Cue]:
    # The segments of one event are pieces of the same line (automatic tracks split words and
    # carry their own spaces), but one event ends where the next begins with no space between.
    events = track.get("events") if isinstance(track, dict) else None
    cues: list[Cue] = []
    start = 0
    for event in events if isinstance(events, list) else []:
        if not isinstance(event, dict):
            continue
        millis = event.get("tStartMs")
        if isinstance(millis, int | float) and not isinstance(millis, bool) and millis >= 0:
            start = int(millis) // 1000
        segs = event.get("segs")
        pieces = [
            seg["utf8"]
            for seg in (segs if isinstance(segs, list) else [])
            if isinstance(seg, dict) and isinstance(seg.get("utf8"), str)
        ]
        text = " ".join("".join(pieces).split())
        if text:
            cues.append(Cue(start=start, text=text))
    return cues


class DecodoProvider(VideoProvider):
    name = Provider.DECODO
    unit = "requests"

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
        cues: list[Cue] = []
        request = subtitle_request(video_id, meta)
        if request is None:
            notes.append(_NO_TRANSCRIPT)
        else:
            try:
                content = await self._decodo.scrape(request)
                spent += 1
                language = request.get("language_code")
                cues = parse_cues(content, language if isinstance(language, str) else None)
            except SourceError as error:
                complete = False
                notes.append(f"The transcript could not be read ({error.message}).")
            else:
                if not cues:
                    notes.append(_NO_TRANSCRIPT)
        transcript = transcript_text(cues)
        if transcript is None:
            notes.append(_NO_COMMENTS)
        return VideoContent(
            provider=self.name,
            info=info,
            transcript=transcript,
            cues=cues,
            spent=spent,
            complete=complete,
            notes=notes,
        )
