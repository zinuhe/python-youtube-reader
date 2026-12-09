import asyncio
import time
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import Provider
from app.errors import SourceError
from app.reader import VideoReader
from app.web.app import create_app, thousands
from tests.fakes import (
    VIDEO_URL,
    FakeProvider,
    fake_factory,
    make_content,
    make_ledger,
    make_reader,
)

BASE = "http://127.0.0.1:8766"


def client_for(factory) -> TestClient:  # type: ignore[no-untyped-def]
    return TestClient(create_app(factory), base_url=BASE, follow_redirects=False)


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
    app = create_app(fake_factory(tmp_path))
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
