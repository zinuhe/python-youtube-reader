"""Doubles shared by the reader, jobs and web tests."""

import json
import re
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from pydantic_ai.messages import ModelMessage, ModelResponse, ToolCallPart
from pydantic_ai.models.function import AgentInfo, FunctionModel

from app.cache import FileCache
from app.config import Provider, Settings
from app.errors import SourceError
from app.history import HistoryStore
from app.jobs import ReaderFactory
from app.models import Comment, VideoContent, VideoInfo
from app.providers.base import VideoProvider
from app.reader import VideoReader
from app.summarizer import VideoSummarizer
from app.usage import UsageLedger

VIDEO_URL = "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
VIDEO_ID = "dQw4w9WgXcQ"


def make_content(provider: Provider = Provider.DECODO, spent: int = 2) -> VideoContent:
    return VideoContent(
        provider=provider,
        info=VideoInfo(
            id=VIDEO_ID,
            title="A talk",
            channel="Some channel",
            url=VIDEO_URL,
            description="About testing.",
            views=1200,
            duration="3:33",
        ),
        transcript="hello there" if provider is Provider.DECODO else None,
        comments=[Comment(author="Ana", text="Nice", likes=3)],
        spent=spent,
    )


class FakeProvider(VideoProvider):
    """Reads a canned video, counts the units like a real provider and can fail on demand."""

    unit = "requests"

    def __init__(
        self,
        ledger: UsageLedger,
        name: Provider = Provider.DECODO,
        content: VideoContent | None = None,
        error: SourceError | None = None,
    ) -> None:
        super().__init__(ledger)
        self.name = name
        self.calls = 0
        self._content = content or make_content(name)
        self._error = error

    async def read(self, video_id: str) -> VideoContent:
        self.calls += 1
        if self._error is not None:
            raise self._error
        self._ledger.record(self._content.spent)
        return self._content


def good_model(summary: str = "Es una charla.", text: str = "") -> FunctionModel:
    """Answers whichever output is asked: a brief summary, notes on a part, or the synthesis.

    ``text`` goes into the notes, to check how the page shows what the model wrote.
    """

    def fn(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        fields = info.output_tools[0].parameters_json_schema["properties"]
        output: dict[str, object]
        if "sections" in fields:
            blocks = len(re.findall(r"\[Bloque \d+\]", str(messages[0])))
            output = {
                "sections": [
                    {"title": f"Sección {n}{text}", "body": f"Notas {n}."}
                    for n in range(1, max(blocks, 2) + 1)
                ],
                "facts": [f"Cuesta 999 dólares{text}"],
                "pros": ["Barato"],
                "cons": ["Cables ásperos"],
            }
        elif "verdict" in fields:
            output = {"summary": summary, "verdict": "Vale la pena.", "topics": ["tema"]}
        else:
            output = {"summary": summary, "key_points": ["Uno", "Dos"], "topics": ["tema"]}
        return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name, json.dumps(output))])

    return FunctionModel(fn)


def recording_model(instructions: list[str]) -> FunctionModel:
    """``good_model`` that also keeps the instructions of every call."""
    inner = good_model().function
    assert inner is not None

    def fn(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        instructions.append(info.instructions or "")
        return inner(messages, info)  # type: ignore[return-value]

    return FunctionModel(fn)


def bad_model() -> FunctionModel:
    def fn(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        bad = {"summary": "x", "key_points": [], "topics": []}
        return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name, json.dumps(bad))])

    return FunctionModel(fn)


def make_ledger(tmp_path: Path, cap: int = 10_000) -> UsageLedger:
    return UsageLedger(tmp_path / "usage.json", cap, lambda: "2026-12")


def make_reader(
    tmp_path: Path,
    provider: FakeProvider | None = None,
    model: FunctionModel | None = None,
    cache: bool = True,
) -> tuple[VideoReader, FakeProvider]:
    provider = provider or FakeProvider(make_ledger(tmp_path))
    summarizer = VideoSummarizer(Settings(), model=model or good_model())
    file_cache = FileCache(tmp_path / "cache") if cache else None
    return VideoReader(provider, summarizer, file_cache), provider


def fake_factory(
    tmp_path: Path, provider: FakeProvider | None = None, model: FunctionModel | None = None
) -> ReaderFactory:
    """A ReaderFactory that always gives the same fake-backed reader."""
    reader, _ = make_reader(tmp_path, provider, model)

    @asynccontextmanager
    async def factory(_: Provider) -> AsyncIterator[VideoReader]:
        yield reader

    return factory


def make_history(tmp_path: Path) -> HistoryStore:
    return HistoryStore(tmp_path / "history.db")
