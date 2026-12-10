from datetime import UTC, datetime
from pathlib import Path

import pytest

from app.export import ExportError, export_note, note_name, to_markdown
from app.history import Entry
from app.models import Language, ReadResult
from tests.test_history import brief, detailed

WHEN = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)


def entry(result: ReadResult | None = None) -> Entry:
    return Entry(id=1, created_at=WHEN, result=result or detailed())


def test_a_detailed_note_has_front_matter_chapters_and_facts() -> None:
    text = to_markdown(entry())
    url = "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
    assert text.startswith('---\ndate: "2026-12-10"\ntags:\n  - youtube\n  - summary\n')
    assert f'video: "{url}"' in text
    assert "detail: detailed" in text
    assert "language: Spanish" in text
    assert "# A talk" in text
    assert "## Verdict\n\nVale la pena." in text
    assert f"### [13:51]({url}&t=831s) Precio" in text
    assert "## Facts\n\n- Acero calibre 14." in text


def test_a_brief_note_has_the_key_points() -> None:
    text = to_markdown(entry(brief()))
    assert "detail: brief" in text
    assert "## Key points\n\n- Uno" in text
    assert "## Topics\n\ntema" in text


def test_a_read_without_summary_says_why() -> None:
    failed = brief(summary_error="No se pudo generar el resumen.").model_copy(
        update={"summary": None}
    )
    assert "> No se pudo generar el resumen." in to_markdown(entry(failed))


def test_quotes_in_the_channel_do_not_break_the_front_matter() -> None:
    result = brief()
    info = result.content.info.model_copy(update={"channel": 'Gluck\'s "Gym"'})
    result = result.model_copy(update={"content": result.content.model_copy(update={"info": info})})
    assert 'channel: "Gluck\'s \\"Gym\\""' in to_markdown(entry(result))


def test_the_note_name_is_a_safe_file_name() -> None:
    result = brief(title='../¿Qué es esto? A/B: "test" #1 [x]')
    name = note_name(entry(result))
    assert "/" not in name and ":" not in name and "#" not in name and "[" not in name
    assert name.endswith(" - brief 2026-12-10")
    assert not name.startswith(".")


def test_a_note_is_created_and_never_overwritten(tmp_path: Path) -> None:
    first = export_note(entry(), tmp_path)
    (tmp_path / first).write_text("editado en Obsidian")
    second = export_note(entry(), tmp_path)
    assert first == "A talk - detailed 2026-12-10.md"
    assert second == "A talk - detailed 2026-12-10 (2).md"
    assert (tmp_path / first).read_text() == "editado en Obsidian"
    assert (tmp_path / second).read_text().startswith("---")


def test_without_a_folder_or_with_a_missing_one_it_fails(tmp_path: Path) -> None:
    with pytest.raises(ExportError, match="OBSIDIAN_DIR"):
        export_note(entry(), None)
    with pytest.raises(ExportError, match="does not exist"):
        export_note(entry(), tmp_path / "no-hay")


def test_the_note_says_the_language_of_the_summary() -> None:
    result = brief().model_copy(update={"language": Language.FRENCH})
    assert "language: French" in to_markdown(entry(result))
