from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field

from app.config import Provider


class Frozen(BaseModel):
    model_config = ConfigDict(frozen=True)


class Basis(StrEnum):
    """What the summary is built from."""

    TRANSCRIPT = "transcript"
    DESCRIPTION_AND_COMMENTS = "description_and_comments"


class Detail(StrEnum):
    """How much the summary says: a short overview or notes section by section."""

    BRIEF = "brief"
    DETAILED = "detailed"

    @classmethod
    def _missing_(cls, value: object) -> Detail | None:
        # Reads saved before the interface was in English carry the Spanish names.
        return {"breve": cls.BRIEF, "detallado": cls.DETAILED}.get(str(value))


class Language(StrEnum):
    """The language the summary is written in, whatever the video's; the six most spoken."""

    ENGLISH = "en"
    CHINESE = "zh"
    HINDI = "hi"
    SPANISH = "es"
    FRENCH = "fr"
    ARABIC = "ar"


class Chapter(Frozen):
    """A chapter the uploader marked in the video: where it starts (seconds) and its title."""

    start: int
    title: str


class Cue(Frozen):
    """One caption line and the second it starts at."""

    start: int
    text: str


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
    chapters: list[Chapter] = []


class Comment(Frozen):
    author: str
    text: str
    likes: int | None = None


class VideoContent(Frozen):
    """What a provider read: the video's data, never a summary."""

    provider: Provider
    info: VideoInfo
    transcript: str | None = None
    # The transcript line by line with its time, to cut it by chapter. Empty when the provider
    # gives no timing (Google) or the read was cached before cues were kept.
    cues: list[Cue] = []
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
    """What the model produces, in the language asked for."""

    summary: str
    key_points: list[str] = Field(min_length=1)
    topics: list[str] = []


class Section(Frozen):
    """One part of a detailed summary; ``start`` (seconds) when it is one of the chapters."""

    title: str
    body: str
    start: int | None = None


class DetailedSummary(Frozen):
    """Notes section by section, the concrete facts, what the video praises and criticizes."""

    summary: str
    sections: list[Section] = Field(min_length=1)
    facts: list[str] = []
    pros: list[str] = []
    cons: list[str] = []
    verdict: str = ""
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
    detail: Detail = Detail.BRIEF
    # Reads kept before the choice existed were all summarized in Spanish.
    language: Language = Language.SPANISH
    # The one that matches ``detail``; neither when the model failed.
    summary: VideoSummary | None = None
    detailed: DetailedSummary | None = None
    # Why there is no summary (shown instead of it); None when there is one.
    summary_error: str | None = None
    spend: Spend
    from_cache: bool = False
    # Summarized again from a read kept in the history: nothing was asked to the provider.
    from_history: bool = False
