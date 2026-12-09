"""YouTube's official Data API v3: the video's data and its top comments, never a transcript.

``captions.download`` needs OAuth and being the video's owner, so an API key cannot read
transcripts: this provider summarizes from the title, description and top comments, and says so.
Quota: ``videos.list`` and ``commentThreads.list`` cost 1 unit each, out of the 10 000 units
YouTube gives a project per day (the day resets at midnight Pacific time). The key travels in the
``x-goog-api-key`` header, never in the URL, so no error message can carry it. Google counts at
least one unit for a request that fails as invalid, so any answer counts as billed except the
quota errors themselves.
"""

import re
from collections.abc import Mapping

import httpx
from pydantic import SecretStr

from app.config import Provider
from app.errors import SourceError
from app.models import Comment, VideoContent, VideoInfo
from app.providers.base import VideoProvider
from app.usage import UsageLedger

API_URL = "https://www.googleapis.com/youtube/v3"
WATCH_URL = "https://www.youtube.com/watch?v="
_ISO_DURATION = re.compile(r"^PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?$")
_QUOTA_REASONS = {"quotaExceeded", "dailyLimitExceeded", "rateLimitExceeded"}


def format_duration(iso: str | None) -> str | None:
    """``"PT17M37S"`` -> ``"17:37"``; ``"PT1H2M3S"`` -> ``"1:02:03"``; None if unreadable."""
    match = _ISO_DURATION.match(iso or "")
    if match is None or not any(match.groups()):
        return None
    hours, minutes, seconds = (int(g or 0) for g in match.groups())
    if hours:
        return f"{hours}:{minutes:02d}:{seconds:02d}"
    return f"{minutes}:{seconds:02d}"


def _reason(response: httpx.Response) -> str:
    """The machine reason in a Google API error body ("quotaExceeded"), never the key."""
    try:
        reason = response.json()["error"]["errors"][0]["reason"]
    except ValueError, KeyError, IndexError, TypeError:
        return ""
    return reason if isinstance(reason, str) else ""


def _count(value: object) -> int | None:
    return int(value) if isinstance(value, str) and value.isdigit() else None


def _thumbnail(snippet: Mapping[str, object]) -> str | None:
    thumbnails = snippet.get("thumbnails")
    if not isinstance(thumbnails, dict):
        return None
    for size in ("medium", "high", "default"):
        entry = thumbnails.get(size)
        url = entry.get("url") if isinstance(entry, dict) else None
        if isinstance(url, str) and url.startswith("https://"):
            return url
    return None


def parse_video(video_id: str, data: object) -> VideoInfo:
    """The video in a ``videos.list`` answer; SourceError if there is none (private or gone)."""
    items = data.get("items") if isinstance(data, dict) else None
    item = items[0] if isinstance(items, list) and items else None
    snippet = item.get("snippet") if isinstance(item, dict) else None
    if not isinstance(item, dict) or not isinstance(snippet, dict):
        raise SourceError("google", "video not found (it may be private or removed)")
    title = snippet.get("title")
    channel = snippet.get("channelTitle")
    description = snippet.get("description")
    published = snippet.get("publishedAt")
    stats = item.get("statistics")
    stats = stats if isinstance(stats, dict) else {}
    details = item.get("contentDetails")
    duration = details.get("duration") if isinstance(details, dict) else None
    return VideoInfo(
        id=video_id,
        title=title if isinstance(title, str) and title else "?",
        channel=channel if isinstance(channel, str) and channel else "?",
        url=WATCH_URL + video_id,
        description=description if isinstance(description, str) else "",
        published=published[:10] if isinstance(published, str) else None,
        views=_count(stats.get("viewCount")),
        likes=_count(stats.get("likeCount")),
        comment_count=_count(stats.get("commentCount")),
        duration=format_duration(duration if isinstance(duration, str) else None),
        thumbnail_url=_thumbnail(snippet),
    )


def parse_comments(data: object) -> list[Comment]:
    items = data.get("items") if isinstance(data, dict) else None
    comments: list[Comment] = []
    for item in items if isinstance(items, list) else []:
        snippet = item.get("snippet") if isinstance(item, dict) else None
        top = snippet.get("topLevelComment") if isinstance(snippet, dict) else None
        inner = top.get("snippet") if isinstance(top, dict) else None
        if not isinstance(inner, dict):
            continue
        text = inner.get("textDisplay")
        if not isinstance(text, str) or not text.strip():
            continue
        author = inner.get("authorDisplayName")
        likes = inner.get("likeCount")
        comments.append(
            Comment(
                author=author if isinstance(author, str) and author else "?",
                text=text.strip(),
                likes=likes if isinstance(likes, int) else None,
            )
        )
    return comments


class _Units:
    """The units one ``read`` has used (kept per read, so concurrent reads do not mix)."""

    def __init__(self) -> None:
        self.billed = 0


class GoogleProvider(VideoProvider):
    name = Provider.GOOGLE
    unit = "unidades de cuota"

    def __init__(
        self,
        client: httpx.AsyncClient,
        key: SecretStr | None,
        ledger: UsageLedger,
        max_comments: int = 50,
    ) -> None:
        super().__init__(ledger)
        self._client = client
        self._key = key
        self._max_comments = max_comments

    async def read(self, video_id: str) -> VideoContent:
        if self._key is None:
            raise SourceError(
                self.name, "no key: set YOUTUBE_READER_GOOGLE_API_KEY (see .env.example)"
            )
        used = _Units()
        info = parse_video(
            video_id,
            await self._get(
                "videos", {"part": "snippet,statistics,contentDetails", "id": video_id}, used
            ),
        )
        notes: list[str] = []
        complete = True
        comments: list[Comment] = []
        try:
            comments = parse_comments(
                await self._get(
                    "commentThreads",
                    {
                        "part": "snippet",
                        "videoId": video_id,
                        "order": "relevance",
                        "textFormat": "plainText",
                        "maxResults": self._max_comments,
                    },
                    used,
                )
            )
        except _CommentsDisabled:
            notes.append("Los comentarios están desactivados en este video.")
        except SourceError as error:
            complete = False
            notes.append(f"No se pudieron leer los comentarios ({error.message}).")
        return VideoContent(
            provider=self.name,
            info=info,
            comments=comments,
            spent=used.billed,
            complete=complete,
            notes=notes,
        )

    async def _get(self, path: str, params: Mapping[str, str | int], used: _Units) -> object:
        assert self._key is not None
        status = self._ledger.status()
        if status.billed + 1 > status.cap:
            raise SourceError(
                self.name, f"daily quota of {status.cap} units reached ({status.period})"
            )
        try:
            response = await self._client.get(
                f"{API_URL}/{path}",
                params=dict(params),
                headers={"x-goog-api-key": self._key.get_secret_value()},
            )
        except httpx.HTTPError as error:
            self._ledger.record(billed=False)
            raise SourceError(self.name, f"request failed: {type(error).__name__}") from error
        reason = _reason(response)
        if response.is_error:
            self._record(used, billed=reason not in _QUOTA_REASONS)
            if path == "commentThreads" and reason == "commentsDisabled":
                raise _CommentsDisabled
            suffix = f": {reason}" if reason else ""
            raise SourceError(self.name, f"HTTP {response.status_code}{suffix}")
        self._record(used, billed=True)
        try:
            return response.json()
        except ValueError as error:
            raise SourceError(self.name, "unreadable answer") from error

    def _record(self, used: _Units, billed: bool) -> None:
        self._ledger.record(billed=billed)
        if billed:
            used.billed += 1


class _CommentsDisabled(Exception):
    """The video has comments turned off: not an error, there is just nothing to read."""
