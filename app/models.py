from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field

from app.config import Provider


class Frozen(BaseModel):
    model_config = ConfigDict(frozen=True)


class Basis(StrEnum):
    """What the summary is built from."""

    TRANSCRIPT = "transcript"
    DESCRIPTION_AND_COMMENTS = "description_and_comments"


class VideoInfo(Frozen):
    id: str
    title: str
    channel: str
    url: str
    description: str = ""
    # As the provider gives it: a date ("2025-09-26") or a relative text ("1y ago").
    published: str | None = None
    views: int | None = None
    likes: int | None = None
    comment_count: int | None = None
    duration: str | None = None
    thumbnail_url: str | None = None


class Comment(Frozen):
    author: str
    text: str
    likes: int | None = None


class VideoContent(Frozen):
    """What a provider read: the video's data, never a summary."""

    provider: Provider
    info: VideoInfo
    transcript: str | None = None
    comments: list[Comment] = []
    # Requests (Decodo) or quota units (Google) this read used.
    spent: int = 0
    # False when a part of the read failed (it is noted and the rest is kept): such a read is
    # not cached, so it is tried again next time.
    complete: bool = True
    notes: list[str] = []

    @property
    def basis(self) -> Basis:
        return Basis.TRANSCRIPT if self.transcript else Basis.DESCRIPTION_AND_COMMENTS


class VideoSummary(Frozen):
    """What the model produces, in Spanish."""

    summary: str
    key_points: list[str] = Field(min_length=1)
    topics: list[str] = []


class Spend(Frozen):
    """What the chosen provider has cost: this operation and the current period (local count)."""

    provider: Provider
    unit: str
    this_operation: int
    period_label: str
    period_total: int
    cap: int

    @property
    def remaining(self) -> int:
        return max(0, self.cap - self.period_total)


class ReadResult(Frozen):
    content: VideoContent
    summary: VideoSummary | None = None
    # Why there is no summary (shown instead of it); None when there is one.
    summary_error: str | None = None
    spend: Spend
    from_cache: bool = False
