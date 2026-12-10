import asyncio
import re
import time
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import Provider
from app.errors import SourceError
from app.history import HistoryStore
from app.models import Chapter, Cue
from app.reader import VideoReader
from app.web.app import create_app, thousands
from tests.fakes import (
    VIDEO_URL,
    FakeProvider,
    fake_factory,
    good_model,
    make_content,
    make_ledger,
    make_reader,
)

BASE = "http://127.0.0.1:8766"


def client_for(factory, obsidian_dir: Path | None = None) -> TestClient:  # type: ignore[no-untyped-def]
    # Tests run in their own tmp_path (conftest), so the history file is per test.
    history = HistoryStore(Path.cwd() / "history.db")
    app = create_app(factory, history, obsidian_dir)
    return TestClient(app, base_url=BASE, follow_redirects=False)


@pytest.fixture
def client(tmp_path: Path) -> Iterator[TestClient]:
    with client_for(fake_factory(tmp_path)) as test_client:
        yield test_client


def start(client: TestClient, url: str = VIDEO_URL, **form: str) -> str:
    response = client.post("/read", data={"url": url, **form})
    assert response.status_code == 303, response.text
    return response.headers["location"]


def finished(client: TestClient, location: str) -> str:
    for _ in range(100):
        text = client.get(location).text
        if 'http-equiv="refresh"' not in text:
            return text
        time.sleep(0.02)
    raise AssertionError("the job never finished")


def test_the_form_offers_both_providers_and_has_no_javascript(client: TestClient) -> None:
    text = client.get("/").text
    assert 'name="url"' in text
    assert 'value="decodo" checked' in text
    assert 'value="google"' in text
    assert 'name="no_cache"' in text
    assert 'value="brief" checked' in text
    assert 'value="detailed"' in text
    assert "<script" not in text.lower()


def test_a_read_shows_the_video_the_summary_and_the_spend(client: TestClient) -> None:
    text = finished(client, start(client, provider="decodo"))
    assert "A talk" in text
    assert "Es una charla." in text
    assert "Decodo usage" in text
    assert "2 requests" in text
    assert f"2 of {thousands(10_000)}" in text
    assert f"{thousands(9_998)} left" in text
    assert "This month (2026-12)" in text
    assert "transcript" in text
    assert "<script" not in text.lower()


def test_the_google_result_says_it_did_not_see_the_video(tmp_path: Path) -> None:
    provider = FakeProvider(make_ledger(tmp_path), name=Provider.GOOGLE)
    with client_for(fake_factory(tmp_path, provider)) as client:
        text = finished(client, start(client, provider="google"))
    assert "Google API usage" in text
    assert "Today (2026-12" in text
    assert "the video's content was not seen" in text
    assert "Google Cloud Console" in text


def test_the_second_read_comes_from_the_cache_unless_it_is_ignored(
    client: TestClient, tmp_path: Path
) -> None:
    finished(client, start(client))
    text = finished(client, start(client))
    assert "0 requests (served from the cache)" in text
    text = finished(client, start(client, no_cache="1"))
    assert "2 requests" in text
    assert "cache)" not in text


def test_a_running_job_refreshes_itself(tmp_path: Path) -> None:
    reader, _ = make_reader(tmp_path)

    @asynccontextmanager
    async def slow(_: Provider) -> AsyncIterator[VideoReader]:
        await asyncio.sleep(0.4)
        yield reader

    with client_for(slow) as client:
        location = start(client)
        text = client.get(location).text
        assert 'http-equiv="refresh"' in text
        assert "Working" in text
        assert "A talk" in finished(client, location)


def test_a_bad_link_comes_back_to_the_form_with_what_was_typed(client: TestClient) -> None:
    response = client.post("/read", data={"url": "https://example.com/<b>x"})
    assert response.status_code == 400
    assert "YouTube" in response.text
    assert "<b>x" not in response.text
    assert "&lt;b&gt;x" in response.text


def test_an_unknown_provider_is_refused(client: TestClient) -> None:
    response = client.post("/read", data={"url": VIDEO_URL, "provider": "monid"})
    assert response.status_code == 400
    assert "Decodo" in response.text


def test_a_provider_failure_is_shown_on_the_job_page(tmp_path: Path) -> None:
    provider = FakeProvider(
        make_ledger(tmp_path), error=SourceError("decodo", "no key: set YOUTUBE_READER_DECODO_KEY")
    )
    with client_for(fake_factory(tmp_path, provider)) as client:
        text = finished(client, start(client))
    assert "The video could not be read" in text
    assert "YOUTUBE_READER_DECODO_KEY" in text
    assert 'http-equiv="refresh"' not in text


def test_the_videos_text_is_escaped(tmp_path: Path) -> None:
    evil = make_content()
    evil = evil.model_copy(
        update={
            "info": evil.info.model_copy(
                update={
                    "title": "<script>alert(1)</script>",
                    "thumbnail_url": "javascript:alert(1)",
                }
            )
        }
    )
    provider = FakeProvider(make_ledger(tmp_path), content=evil)
    with client_for(fake_factory(tmp_path, provider)) as client:
        text = finished(client, start(client))
    assert "<script>" not in text
    assert "&lt;script&gt;" in text
    assert "javascript:" not in text


def test_a_host_that_is_not_this_server_is_refused(tmp_path: Path) -> None:
    app = create_app(fake_factory(tmp_path), HistoryStore(tmp_path / "history.db"))
    with TestClient(app, base_url="http://evil.example:8766") as client:
        assert client.get("/").status_code == 400
        assert client.post("/read", data={"url": VIDEO_URL}).status_code == 400


def test_a_post_from_another_origin_is_refused(client: TestClient) -> None:
    response = client.post(
        "/read", data={"url": VIDEO_URL}, headers={"Origin": "https://evil.example"}
    )
    assert response.status_code == 403
    same = client.post("/read", data={"url": VIDEO_URL}, headers={"Origin": BASE})
    assert same.status_code == 303


def test_a_huge_form_is_refused(client: TestClient) -> None:
    response = client.post("/read", data={"url": "https://youtu.be/" + "a" * 5000})
    assert response.status_code == 413


def test_unknown_jobs_are_not_found(client: TestClient) -> None:
    assert client.get("/job/" + "0" * 32).status_code == 404
    assert client.get("/job/not-an-id").status_code == 404
    assert client.get("/nope").status_code == 404


def test_the_stylesheet_is_served(client: TestClient) -> None:
    response = client.get("/static/style.css")
    assert response.status_code == 200
    assert "prefers-color-scheme" in response.text


def test_the_api_docs_are_off(client: TestClient) -> None:
    for path in ("/docs", "/redoc", "/openapi.json"):
        assert client.get(path).status_code == 404


def test_thousands_uses_commas() -> None:
    assert thousands(10_000) == "10,000"
    assert thousands(7) == "7"


def test_the_content_type_is_unsniffable(client: TestClient) -> None:
    assert client.get("/").headers["x-content-type-options"] == "nosniff"


def test_a_detailed_read_shows_notes_facts_pros_and_cons(client: TestClient) -> None:
    text = finished(client, start(client, detail="detailed"))
    assert "By topic" in text
    assert "Sección 1" in text
    assert "Facts" in text
    assert "Cuesta 999 dólares" in text
    assert "Pros" in text and "Barato" in text
    assert "Cons" in text and "Cables ásperos" in text
    assert "Verdict" in text and "Vale la pena." in text
    assert "Key points" not in text


def test_chapters_link_to_their_minute_in_the_video(tmp_path: Path) -> None:
    content = make_content()
    content = content.model_copy(
        update={
            "info": content.info.model_copy(
                update={
                    "chapters": [Chapter(start=0, title="Intro"), Chapter(start=200, title="B")]
                }
            ),
            "cues": [Cue(start=1, text="hola"), Cue(start=201, text="adiós")],
        }
    )
    provider = FakeProvider(make_ledger(tmp_path), content=content)
    with client_for(fake_factory(tmp_path, provider)) as client:
        text = finished(client, start(client, detail="detailed"))
    assert "By chapter" in text
    assert f"{VIDEO_URL}&amp;t=200s" in text
    assert ">3:20</a>" in text


def test_an_unknown_detail_level_is_refused(client: TestClient) -> None:
    response = client.post("/read", data={"url": VIDEO_URL, "detail": "enorme"})
    assert response.status_code == 400
    assert "brief or a detailed" in response.text


def test_the_models_notes_are_escaped(tmp_path: Path) -> None:
    model = good_model(text="<img src=x onerror=alert(1)>")
    with client_for(fake_factory(tmp_path, model=model)) as client:
        text = finished(client, start(client, detail="detailed"))
    assert "<img src=x" not in text
    assert "&lt;img src=x" in text


# --- history ---


def test_a_finished_read_links_to_its_place_in_the_history(client: TestClient) -> None:
    text = finished(client, start(client))
    assert 'href="/history/1"' in text
    assert 'href="/history">History</a>' in text


def test_the_history_lists_searches_and_filters(client: TestClient) -> None:
    finished(client, start(client))
    finished(client, start(client, detail="detailed"))
    text = client.get("/history").text
    assert "2 reads" in text
    assert text.count('href="/history/') >= 2
    assert "1 read match these filters" in client.get("/history?detail=detailed").text
    assert "0 reads" in client.get("/history?q=inexistente").text
    assert "2 reads" in client.get("/history?q=charla").text  # in the summary
    # Unknown filters are ignored rather than failing.
    assert client.get("/history?provider=x&detail=y&page=999").status_code == 200
    assert client.get("/history?page=0").status_code == 422


def test_an_entry_shows_the_summary_and_its_actions(client: TestClient) -> None:
    finished(client, start(client))
    text = client.get("/history/1").text
    assert "Es una charla." in text
    assert 'action="/history/1/summarize"' in text
    assert 'href="/history/1/note.md"' in text
    assert "YOUTUBE_READER_OBSIDIAN_DIR" in text  # no folder set: how to set it
    assert client.get("/history/99").status_code == 404
    assert client.get("/history/abc").status_code == 422


def test_summarizing_again_from_the_history_spends_nothing(tmp_path: Path) -> None:
    provider = FakeProvider(make_ledger(tmp_path))
    with client_for(fake_factory(tmp_path, provider)) as client:
        finished(client, start(client))
        response = client.post("/history/1/summarize", data={"detail": "detailed"})
        assert response.status_code == 303
        text = finished(client, response.headers["location"])
        assert provider.calls == 1
        assert "Facts" in text
        assert "(summarized again from the history)" in text
        assert 'href="/history/2"' in text
        others = client.get("/history/2").text
        assert "Other reads of this video" in others
        assert client.post("/history/1/summarize", data={"detail": "x"}).status_code == 400


def test_the_note_downloads_as_markdown(client: TestClient) -> None:
    finished(client, start(client))
    response = client.get("/history/1/note.md")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/markdown")
    assert (
        "attachment; filename*=UTF-8''A%20talk%20-%20brief%20"
        in response.headers["content-disposition"]
    )
    assert response.text.startswith("---")


def test_a_note_is_created_in_the_obsidian_folder_once(tmp_path: Path) -> None:
    vault = tmp_path / "vault"
    vault.mkdir()
    with client_for(fake_factory(tmp_path), obsidian_dir=vault) as client:
        finished(client, start(client))
        assert "Create note in Obsidian" in client.get("/history/1").text
        response = client.post("/history/1/obsidian")
        assert response.status_code == 303
        text = client.get(response.headers["location"]).text
        assert "Note created in Obsidian" in text
        assert client.post("/history/1/obsidian").status_code == 303
        assert "in Obsidian" in client.get("/history").text
    notes = list(vault.iterdir())
    assert len(notes) == 1
    assert notes[0].name.startswith("A talk - brief ")


def test_a_missing_obsidian_folder_is_reported(tmp_path: Path) -> None:
    with client_for(fake_factory(tmp_path), obsidian_dir=tmp_path / "no-hay") as client:
        finished(client, start(client))
        response = client.post("/history/1/obsidian")
        assert response.status_code == 400
        assert "does not exist" in response.text


def test_deleting_asks_first_and_then_removes_it(client: TestClient) -> None:
    finished(client, start(client))
    assert "Delete this read?" in client.get("/history/1/delete").text
    assert client.get("/history/1").status_code == 200
    response = client.post("/history/1/delete")
    assert response.status_code == 303
    assert client.get("/history/1").status_code == 404
    assert client.post("/history/1/delete").status_code == 404


def test_history_posts_from_another_origin_are_refused(client: TestClient) -> None:
    finished(client, start(client))
    evil = {"Origin": "https://evil.example"}
    assert client.post("/history/1/delete", headers=evil).status_code == 403
    assert client.post("/history/1/summarize", headers=evil).status_code == 403
    assert client.post("/history/1/obsidian", headers=evil).status_code == 403
    assert client.get("/history/1").status_code == 200


def test_the_history_escapes_what_comes_from_the_video(tmp_path: Path) -> None:
    evil = make_content()
    evil = evil.model_copy(
        update={"info": evil.info.model_copy(update={"title": "<script>alert(1)</script>"})}
    )
    provider = FakeProvider(make_ledger(tmp_path), content=evil)
    with client_for(fake_factory(tmp_path, provider)) as client:
        finished(client, start(client))
        for page in ("/history", "/history/1", "/history/1/delete"):
            text = client.get(page).text
            assert "<script>" not in text
            assert "&lt;script&gt;" in text


def test_a_running_read_has_a_stop_button_that_stops_it(tmp_path: Path) -> None:
    reader, provider = make_reader(tmp_path)

    @asynccontextmanager
    async def slow(_: Provider) -> AsyncIterator[VideoReader]:
        await asyncio.sleep(5)
        yield reader

    with client_for(slow) as client:
        location = start(client)
        text = client.get(location).text
        assert f'action="{location}/stop"' in text
        response = client.post(f"{location}/stop")
        assert response.status_code == 303
        text = client.get(location).text
        assert "The read was stopped" in text
        assert 'http-equiv="refresh"' not in text
        assert "Stop</button>" not in text
        assert provider.calls == 0
        assert "0 reads" in client.get("/history").text


def test_stopping_needs_a_known_job_and_the_same_origin(client: TestClient) -> None:
    assert client.post(f"/job/{'0' * 32}/stop").status_code == 404
    location = start(client)
    evil = {"Origin": "https://evil.example"}
    assert client.post(f"{location}/stop", headers=evil).status_code == 403


def test_a_read_kept_with_a_spanish_unit_shows_it_in_english(client: TestClient) -> None:
    finished(client, start(client))
    history = HistoryStore(Path.cwd() / "history.db")
    entry = history.get(1)
    assert entry is not None
    spend = entry.result.spend.model_copy(update={"unit": "peticiones"})
    history.add(entry.result.model_copy(update={"spend": spend}))
    text = client.get("/history/2").text
    assert "peticiones" not in text
    assert "requests" in text


def test_the_form_offers_six_languages_with_spanish_first_chosen(client: TestClient) -> None:
    text = client.get("/").text
    options = re.findall(r'<option value="(\w+)"', text)
    assert options == ["en", "zh", "hi", "es", "fr", "ar"]
    assert '<option value="es" selected>Spanish (Español)' in text


def test_the_chosen_language_reaches_the_result_and_the_history(client: TestClient) -> None:
    text = finished(client, start(client, language="fr"))
    assert 'lang="fr"' in text
    assert 'dir="rtl"' not in text
    entry = client.get("/history/1").text
    assert "French (Français)" in entry
    assert '<option value="fr" selected>' in entry
    assert "French (Français)" in client.get("/history").text


def test_arabic_is_shown_right_to_left(client: TestClient) -> None:
    text = finished(client, start(client, language="ar"))
    assert 'lang="ar" dir="rtl"' in text


def test_an_unknown_language_is_refused(client: TestClient) -> None:
    response = client.post("/read", data={"url": VIDEO_URL, "language": "xx"})
    assert response.status_code == 400
    assert "languages in the list" in response.text


def test_summarizing_again_can_change_the_language(client: TestClient) -> None:
    finished(client, start(client))
    response = client.post("/history/1/summarize", data={"detail": "brief", "language": "hi"})
    assert response.status_code == 303
    text = finished(client, response.headers["location"])
    assert 'lang="hi"' in text
    without = client.post("/history/1/summarize", data={"detail": "brief"})
    assert 'lang="es"' in finished(client, without.headers["location"])
    bad = client.post("/history/1/summarize", data={"detail": "brief", "language": "xx"})
    assert bad.status_code == 400


def test_the_form_starts_with_what_the_tool_does(client: TestClient) -> None:
    text = client.get("/").text
    intro = text.index('class="intro"')
    assert intro < text.index("<form")
    assert "summary written by a local AI model" in text
    assert "this computer" not in text
    assert "<title>YouTube Summarizer</title>" in text
    assert "YouTube Summarizer</a></h1>" in text


def test_every_page_has_the_icon(client: TestClient) -> None:
    for page in ("/", "/history"):
        text = client.get(page).text
        assert '<link rel="icon" href="/static/icon.svg" type="image/svg+xml">' in text
        assert 'href="/static/apple-touch-icon.png"' in text
        assert '<img src="/static/icon.svg"' in text
    svg = client.get("/static/icon.svg")
    assert svg.status_code == 200
    assert svg.headers["content-type"].startswith("image/svg+xml")
    png = client.get("/static/apple-touch-icon.png")
    assert png.status_code == 200 and png.content.startswith(b"\x89PNG")
