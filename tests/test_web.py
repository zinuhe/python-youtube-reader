import asyncio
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
    assert 'value="breve" checked' in text
    assert 'value="detallado"' in text
    assert "<script" not in text.lower()


def test_a_read_shows_the_video_the_summary_and_the_spend(client: TestClient) -> None:
    text = finished(client, start(client, provider="decodo"))
    assert "A talk" in text
    assert "Es una charla." in text
    assert "Gasto de Decodo" in text
    assert "2 peticiones" in text
    assert f"2 de {thousands(10_000)}" in text
    assert f"quedan {thousands(9_998)}" in text
    assert "Este mes (2026-12)" in text
    assert "transcripción" in text
    assert "<script" not in text.lower()


def test_the_google_result_says_it_did_not_see_the_video(tmp_path: Path) -> None:
    provider = FakeProvider(make_ledger(tmp_path), name=Provider.GOOGLE)
    with client_for(fake_factory(tmp_path, provider)) as client:
        text = finished(client, start(client, provider="google"))
    assert "Gasto de API de Google" in text
    assert "Hoy (2026-12" in text
    assert "no se vio el contenido del video" in text
    assert "Google Cloud Console" in text


def test_the_second_read_comes_from_the_cache_unless_it_is_ignored(
    client: TestClient, tmp_path: Path
) -> None:
    finished(client, start(client))
    text = finished(client, start(client))
    assert "0 peticiones (salió de la caché)" in text
    text = finished(client, start(client, no_cache="1"))
    assert "2 peticiones" in text
    assert "caché)" not in text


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
        assert "Trabajando" in text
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
    assert "No se pudo leer el video" in text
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


def test_thousands_uses_a_no_break_space() -> None:
    assert thousands(10_000) == "10 000"
    assert thousands(7) == "7"


def test_the_content_type_is_unsniffable(client: TestClient) -> None:
    assert client.get("/").headers["x-content-type-options"] == "nosniff"


def test_a_detailed_read_shows_notes_facts_pros_and_cons(client: TestClient) -> None:
    text = finished(client, start(client, detail="detallado"))
    assert "Por tema" in text
    assert "Sección 1" in text
    assert "Datos concretos" in text
    assert "Cuesta 999 dólares" in text
    assert "A favor" in text and "Barato" in text
    assert "En contra" in text and "Cables ásperos" in text
    assert "Conclusión" in text and "Vale la pena." in text
    assert "Puntos clave" not in text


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
        text = finished(client, start(client, detail="detallado"))
    assert "Por capítulo" in text
    assert f"{VIDEO_URL}&amp;t=200s" in text
    assert ">3:20</a>" in text


def test_an_unknown_detail_level_is_refused(client: TestClient) -> None:
    response = client.post("/read", data={"url": VIDEO_URL, "detail": "enorme"})
    assert response.status_code == 400
    assert "breve o detallado" in response.text


def test_the_models_notes_are_escaped(tmp_path: Path) -> None:
    model = good_model(text="<img src=x onerror=alert(1)>")
    with client_for(fake_factory(tmp_path, model=model)) as client:
        text = finished(client, start(client, detail="detallado"))
    assert "<img src=x" not in text
    assert "&lt;img src=x" in text


# --- history ---


def test_a_finished_read_links_to_its_place_in_the_history(client: TestClient) -> None:
    text = finished(client, start(client))
    assert 'href="/historial/1"' in text
    assert 'href="/historial">Historial</a>' in text


def test_the_history_lists_searches_and_filters(client: TestClient) -> None:
    finished(client, start(client))
    finished(client, start(client, detail="detallado"))
    text = client.get("/historial").text
    assert "2 lecturas" in text
    assert text.count('href="/historial/') >= 2
    assert "1 lectura con esos filtros" in client.get("/historial?detail=detallado").text
    assert "0 lecturas" in client.get("/historial?q=inexistente").text
    assert "2 lecturas" in client.get("/historial?q=charla").text  # in the summary
    # Unknown filters are ignored rather than failing.
    assert client.get("/historial?provider=x&detail=y&page=999").status_code == 200
    assert client.get("/historial?page=0").status_code == 422


def test_an_entry_shows_the_summary_and_its_actions(client: TestClient) -> None:
    finished(client, start(client))
    text = client.get("/historial/1").text
    assert "Es una charla." in text
    assert 'action="/historial/1/resumir"' in text
    assert 'href="/historial/1/nota.md"' in text
    assert "YOUTUBE_READER_OBSIDIAN_DIR" in text  # no folder set: how to set it
    assert client.get("/historial/99").status_code == 404
    assert client.get("/historial/abc").status_code == 422


def test_summarizing_again_from_the_history_spends_nothing(tmp_path: Path) -> None:
    provider = FakeProvider(make_ledger(tmp_path))
    with client_for(fake_factory(tmp_path, provider)) as client:
        finished(client, start(client))
        response = client.post("/historial/1/resumir", data={"detail": "detallado"})
        assert response.status_code == 303
        text = finished(client, response.headers["location"])
        assert provider.calls == 1
        assert "Datos concretos" in text
        assert "(resumido de nuevo desde el historial)" in text
        assert 'href="/historial/2"' in text
        others = client.get("/historial/2").text
        assert "Otras lecturas de este video" in others
        assert client.post("/historial/1/resumir", data={"detail": "x"}).status_code == 400


def test_the_note_downloads_as_markdown(client: TestClient) -> None:
    finished(client, start(client))
    response = client.get("/historial/1/nota.md")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/markdown")
    assert (
        "attachment; filename*=UTF-8''A%20talk%20-%20breve%20"
        in response.headers["content-disposition"]
    )
    assert response.text.startswith("---")


def test_a_note_is_created_in_the_obsidian_folder_once(tmp_path: Path) -> None:
    vault = tmp_path / "vault"
    vault.mkdir()
    with client_for(fake_factory(tmp_path), obsidian_dir=vault) as client:
        finished(client, start(client))
        assert "Crear nota en Obsidian" in client.get("/historial/1").text
        response = client.post("/historial/1/obsidian")
        assert response.status_code == 303
        text = client.get(response.headers["location"]).text
        assert "Nota creada en Obsidian" in text
        assert client.post("/historial/1/obsidian").status_code == 303
        assert "en Obsidian" in client.get("/historial").text
    notes = list(vault.iterdir())
    assert len(notes) == 1
    assert notes[0].name.startswith("A talk - breve ")


def test_a_missing_obsidian_folder_is_reported(tmp_path: Path) -> None:
    with client_for(fake_factory(tmp_path), obsidian_dir=tmp_path / "no-hay") as client:
        finished(client, start(client))
        response = client.post("/historial/1/obsidian")
        assert response.status_code == 400
        assert "no existe" in response.text


def test_deleting_asks_first_and_then_removes_it(client: TestClient) -> None:
    finished(client, start(client))
    assert "¿Borrar esta lectura?" in client.get("/historial/1/borrar").text
    assert client.get("/historial/1").status_code == 200
    response = client.post("/historial/1/borrar")
    assert response.status_code == 303
    assert client.get("/historial/1").status_code == 404
    assert client.post("/historial/1/borrar").status_code == 404


def test_history_posts_from_another_origin_are_refused(client: TestClient) -> None:
    finished(client, start(client))
    evil = {"Origin": "https://evil.example"}
    assert client.post("/historial/1/borrar", headers=evil).status_code == 403
    assert client.post("/historial/1/resumir", headers=evil).status_code == 403
    assert client.post("/historial/1/obsidian", headers=evil).status_code == 403
    assert client.get("/historial/1").status_code == 200


def test_the_history_escapes_what_comes_from_the_video(tmp_path: Path) -> None:
    evil = make_content()
    evil = evil.model_copy(
        update={"info": evil.info.model_copy(update={"title": "<script>alert(1)</script>"})}
    )
    provider = FakeProvider(make_ledger(tmp_path), content=evil)
    with client_for(fake_factory(tmp_path, provider)) as client:
        finished(client, start(client))
        for page in ("/historial", "/historial/1", "/historial/1/borrar"):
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
        assert f'action="{location}/parar"' in text
        response = client.post(f"{location}/parar")
        assert response.status_code == 303
        text = client.get(location).text
        assert "Se paró la lectura" in text
        assert 'http-equiv="refresh"' not in text
        assert "Parar</button>" not in text
        assert provider.calls == 0
        assert "0 lecturas" in client.get("/historial").text


def test_stopping_needs_a_known_job_and_the_same_origin(client: TestClient) -> None:
    assert client.post(f"/job/{'0' * 32}/parar").status_code == 404
    location = start(client)
    evil = {"Origin": "https://evil.example"}
    assert client.post(f"{location}/parar", headers=evil).status_code == 403
