import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path

from app.config import Provider
from app.history import MIGRATIONS, HistoryStore, fold
from app.models import (
    Detail,
    DetailedSummary,
    Language,
    ReadResult,
    Section,
    Spend,
    VideoContent,
    VideoSummary,
)
from tests.fakes import make_content

START = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)


def spend(provider: Provider = Provider.DECODO) -> Spend:
    return Spend(
        provider=provider,
        unit="requests",
        this_operation=2,
        period_label="2026-12",
        period_total=8,
        cap=10_000,
    )


def brief(title: str = "A talk", summary: str = "Es una charla.", **changes: object) -> ReadResult:
    content: VideoContent = make_content()
    content = content.model_copy(update={"info": content.info.model_copy(update={"title": title})})
    result = ReadResult(
        content=content,
        summary=VideoSummary(summary=summary, key_points=["Uno"], topics=["tema"]),
        spend=spend(),
    )
    return result.model_copy(update=changes)


def detailed() -> ReadResult:
    return ReadResult(
        content=make_content(),
        detail=Detail.DETAILED,
        detailed=DetailedSummary(
            summary="Un rack barato.",
            sections=[Section(title="Precio", body="Cuesta 650 dólares.", start=831)],
            facts=["Acero calibre 14."],
            verdict="Vale la pena.",
        ),
        spend=spend(),
    )


def store(tmp_path: Path) -> HistoryStore:
    return HistoryStore(tmp_path / "history.db")


def test_a_read_comes_back_as_it_was_saved(tmp_path: Path) -> None:
    history = store(tmp_path)
    entry_id = history.add(detailed(), when=START)
    entry = history.get(entry_id)
    assert entry is not None
    assert entry.created_at == START
    assert entry.result == detailed()
    assert entry.obsidian_note is None
    assert history.get(entry_id + 1) is None


def test_the_transcript_and_timings_are_kept(tmp_path: Path) -> None:
    history = store(tmp_path)
    entry = history.get(history.add(brief()))
    assert entry is not None
    assert entry.result.content.transcript == make_content().transcript


def test_a_read_without_summary_is_kept_too(tmp_path: Path) -> None:
    history = store(tmp_path)
    failed = brief(summary_error="No se pudo generar el resumen.").model_copy(
        update={"summary": None}
    )
    entry = history.get(history.add(failed))
    assert entry is not None
    assert entry.result.summary is None
    assert entry.result.summary_error


def test_newest_first_and_pages(tmp_path: Path) -> None:
    history = store(tmp_path)
    for n in range(5):
        history.add(brief(title=f"Video {n}"), when=START + timedelta(minutes=n))
    first = history.search(page_size=2)
    assert [e.result.content.info.title for e in first.entries] == ["Video 4", "Video 3"]
    assert (first.total, first.page, first.pages) == (5, 1, 3)
    last = history.search(page=99, page_size=2)
    assert last.page == 3
    assert [e.result.content.info.title for e in last.entries] == ["Video 0"]


def test_search_finds_every_word_in_title_channel_or_summary_without_accents(
    tmp_path: Path,
) -> None:
    history = store(tmp_path)
    history.add(brief(title="Camión eléctrico", summary="Prueba en la montaña."))
    history.add(brief(title="Bicicleta", summary="Un camión pasa cerca."))
    history.add(detailed())
    assert history.search("camion").total == 2
    assert history.search("CAMIÓN montaña").total == 1
    assert history.search("calibre 14").total == 1  # a fact of the detailed summary
    assert history.search("dólares").total == 1  # a section's body
    assert history.search("nada parecido").total == 0


def test_like_wildcards_in_the_query_are_literal(tmp_path: Path) -> None:
    history = store(tmp_path)
    history.add(brief(title="Rebaja del 50% hoy"))
    history.add(brief(title="Otra cosa"))
    assert history.search("50%").total == 1
    assert history.search("%").total == 1
    assert history.search("_").total == 0


def test_filters_by_provider_and_detail(tmp_path: Path) -> None:
    history = store(tmp_path)
    history.add(brief())
    history.add(detailed())
    google = brief().model_copy(
        update={
            "content": make_content(Provider.GOOGLE),
            "spend": spend(Provider.GOOGLE),
        }
    )
    history.add(google)
    assert history.search(detail=Detail.DETAILED).total == 1
    assert history.search(detail=Detail.BRIEF).total == 2
    assert history.search(provider=Provider.GOOGLE).total == 1
    assert history.search(provider=Provider.DECODO, detail=Detail.BRIEF).total == 1


def test_other_reads_of_the_same_video(tmp_path: Path) -> None:
    history = store(tmp_path)
    first = history.add(brief(), when=START)
    second = history.add(detailed(), when=START + timedelta(hours=1))
    assert [e.id for e in history.for_video(make_content().info.id, exclude=first)] == [second]
    assert len(history.for_video(make_content().info.id)) == 2
    assert history.for_video("otro-video") == []


def test_delete_and_mark_exported(tmp_path: Path) -> None:
    history = store(tmp_path)
    entry_id = history.add(brief())
    history.mark_exported(entry_id, "A talk - brief 2026-12-10.md")
    entry = history.get(entry_id)
    assert entry is not None and entry.obsidian_note == "A talk - brief 2026-12-10.md"
    assert history.delete(entry_id)
    assert not history.delete(entry_id)
    assert history.get(entry_id) is None


def test_reopening_keeps_the_data_and_the_schema_version(tmp_path: Path) -> None:
    entry_id = store(tmp_path).add(brief())
    again = store(tmp_path)
    assert again.get(entry_id) is not None
    with sqlite3.connect(tmp_path / "history.db") as db:
        assert db.execute("PRAGMA user_version").fetchone()[0] == len(MIGRATIONS)


def test_fold() -> None:
    assert fold("  Camión  ELÉCTRICO ñ ") == "camion electrico n"


def test_reads_saved_with_the_spanish_level_names_still_open_and_filter(tmp_path: Path) -> None:
    path = tmp_path / "history.db"
    entry_id = HistoryStore(path).add(brief())
    # Put the row back as the first version of the schema wrote it.
    with sqlite3.connect(path) as db:
        db.execute(
            "UPDATE summaries SET detail = 'breve',"
            ' result = replace(result, \'"detail":"brief"\', \'"detail":"breve"\')'
        )
        db.execute("PRAGMA user_version = 1")
    db.close()
    history = HistoryStore(path)
    entry = history.get(entry_id)
    assert entry is not None and entry.result.detail is Detail.BRIEF
    assert history.search(detail=Detail.BRIEF).total == 1
    with sqlite3.connect(path) as db:
        assert db.execute("PRAGMA user_version").fetchone()[0] == len(MIGRATIONS)
    db.close()


def test_a_read_kept_before_languages_existed_is_in_spanish(tmp_path: Path) -> None:
    path = tmp_path / "history.db"
    history = HistoryStore(path)
    entry_id = history.add(brief().model_copy(update={"language": Language.ARABIC}))
    with sqlite3.connect(path) as db:
        db.execute("UPDATE summaries SET result = replace(result, ',\"language\":\"ar\"', '')")
    db.close()
    entry = history.get(entry_id)
    assert entry is not None and entry.result.language is Language.SPANISH
