from pathlib import Path

import pytest

from app.config import Provider
from app.errors import ModelUnavailable, SourceError
from app.models import Basis, Detail, Language
from tests.fakes import (
    VIDEO_URL,
    FakeProvider,
    bad_model,
    make_content,
    make_ledger,
    make_reader,
    recording_model,
)


async def test_reads_summarizes_and_reports_the_spend(tmp_path: Path) -> None:
    reader, provider = make_reader(tmp_path)
    result = await reader.read(VIDEO_URL)
    assert provider.calls == 1
    assert result.summary is not None
    assert result.summary.summary == "Es una charla."
    assert result.content.basis is Basis.TRANSCRIPT
    assert result.spend.provider is Provider.DECODO
    assert (result.spend.this_operation, result.spend.period_total) == (2, 2)
    assert not result.from_cache


async def test_the_second_read_comes_from_the_cache_and_costs_nothing(tmp_path: Path) -> None:
    reader, provider = make_reader(tmp_path)
    await reader.read(VIDEO_URL)
    again = await reader.read(VIDEO_URL)
    assert provider.calls == 1
    assert again.from_cache
    assert again.spend.this_operation == 0
    assert again.spend.period_total == 2
    assert again.summary is not None


async def test_ignoring_the_cache_reads_again_and_spends_again(tmp_path: Path) -> None:
    reader, provider = make_reader(tmp_path)
    await reader.read(VIDEO_URL)
    again = await reader.read(VIDEO_URL, use_cache=False)
    assert provider.calls == 2
    assert not again.from_cache
    assert (again.spend.this_operation, again.spend.period_total) == (2, 4)


async def test_an_incomplete_read_is_not_cached(tmp_path: Path) -> None:
    content = make_content().model_copy(update={"complete": False})
    provider = FakeProvider(make_ledger(tmp_path), content=content)
    reader, _ = make_reader(tmp_path, provider)
    await reader.read(VIDEO_URL)
    await reader.read(VIDEO_URL)
    assert provider.calls == 2


async def test_a_bad_link_calls_nothing(tmp_path: Path) -> None:
    reader, provider = make_reader(tmp_path)
    with pytest.raises(ValueError):
        await reader.read("https://example.com/x")
    assert provider.calls == 0


async def test_ollama_down_fails_before_the_provider_is_called(tmp_path: Path) -> None:
    reader, provider = make_reader(tmp_path)

    async def down() -> None:
        raise ModelUnavailable("Could not reach Ollama")

    reader._summarizer.preflight = down  # type: ignore[method-assign]
    with pytest.raises(ModelUnavailable):
        await reader.read(VIDEO_URL)
    assert provider.calls == 0
    assert provider.spend(0).period_total == 0


async def test_a_provider_error_propagates(tmp_path: Path) -> None:
    provider = FakeProvider(make_ledger(tmp_path), error=SourceError("decodo", "boom"))
    reader, _ = make_reader(tmp_path, provider)
    with pytest.raises(SourceError, match="boom"):
        await reader.read(VIDEO_URL)


async def test_a_failed_summary_keeps_the_video_and_the_spend(tmp_path: Path) -> None:
    reader, _ = make_reader(tmp_path, model=bad_model())
    result = await reader.read(VIDEO_URL)
    assert result.summary is None
    assert result.summary_error is not None
    assert result.content.info.title == "A talk"
    assert result.spend.this_operation == 2


async def test_each_provider_has_its_own_cache_entry(tmp_path: Path) -> None:
    decodo, provider_d = make_reader(tmp_path)
    await decodo.read(VIDEO_URL)
    google_provider = FakeProvider(make_ledger(tmp_path), name=Provider.GOOGLE)
    google, _ = make_reader(tmp_path, google_provider)
    result = await google.read(VIDEO_URL)
    assert google_provider.calls == 1
    assert not result.from_cache
    assert result.content.basis is Basis.DESCRIPTION_AND_COMMENTS


async def test_the_detailed_mode_gives_notes_and_no_brief_summary(tmp_path: Path) -> None:
    reader, provider = make_reader(tmp_path)
    result = await reader.read(VIDEO_URL, detail=Detail.DETAILED)
    assert result.detail is Detail.DETAILED
    assert result.summary is None
    assert result.detailed is not None
    assert result.detailed.verdict == "Vale la pena."
    assert result.spend.this_operation == 2


async def test_a_cached_video_can_be_read_again_in_detail_for_free(tmp_path: Path) -> None:
    reader, provider = make_reader(tmp_path)
    await reader.read(VIDEO_URL)
    again = await reader.read(VIDEO_URL, detail=Detail.DETAILED)
    assert provider.calls == 1
    assert again.from_cache
    assert again.spend.this_operation == 0
    assert again.detailed is not None


async def test_the_summary_is_written_in_the_chosen_language(tmp_path: Path) -> None:
    seen: list[str] = []
    reader, _ = make_reader(tmp_path, model=recording_model(seen))
    first = await reader.read(VIDEO_URL)
    assert first.language is Language.SPANISH
    assert "Escribe todo en español" in seen[-1]
    hindi = await reader.read(VIDEO_URL, detail=Detail.DETAILED, language=Language.HINDI)
    assert hindi.language is Language.HINDI
    assert "Escribe todo en hindi" in seen[-1]
    again = await reader.summarize_again(first.content, Detail.BRIEF, Language.ENGLISH)
    assert again.language is Language.ENGLISH
    assert seen[-1].endswith("Write the whole answer in English.")
