"""The Decodo client and provider, against hand-made answers and trimmed real ones.

The hand-made answers cover the edge cases; ``tests/fixtures/decodo_*.json`` were recorded from
Decodo on 2026-12-09 ("Me at the zoo", with ``formats`` and most thumbnails cut out).
"""

import json
from collections.abc import Callable
from pathlib import Path

import httpx
import pytest
from pydantic import SecretStr

from app.config import Provider
from app.decodo import DecodoClient
from app.errors import SourceError
from app.models import Basis
from app.providers.decodo import (
    DecodoProvider,
    format_seconds,
    parse_metadata,
    parse_transcript,
    subtitle_request,
)
from app.usage import UsageLedger

KEY = "decodo-secret-key-123"
VIDEO_ID = "dQw4w9WgXcQ"
FIXTURES = Path(__file__).parent / "fixtures"


def wrap(content: object) -> dict[str, object]:
    return {"results": [{"content": content, "status_code": 200}]}


def metadata(**changes: object) -> dict[str, object]:
    results: dict[str, object] = {
        "title": "Never Gonna Give You Up",
        "uploader": "Rick Astley",
        "description": "The official video.",
        "upload_date": "20091025",
        "duration": 213,
        "view_count": 1_500_000_000,
        "like_count": 18_000_000,
        "comment_count": 2_000_000,
        "thumbnails": [
            {"url": "https://i.ytimg.com/vi/x/default.jpg", "width": 120, "height": 90},
            {"url": "https://i.ytimg.com/vi/x/hq720.jpg", "width": 686, "height": 386},
            {"url": "https://i.ytimg.com/vi/x/sd.jpg", "width": 640, "height": 480},
            {"url": "http://i.ytimg.com/vi/x/insecure.jpg", "width": 400, "height": 300},
        ],
        "is_transcript_available": True,
        "user_subtitle_languages": [],
        "generated_subtitle_languages": ["en"],
    }
    results.update(changes)
    return wrap({"results": results, "parse_status_code": 12000})


def track(*pieces: str) -> dict[str, object]:
    return {
        "events": [{"tStartMs": 0, "dDurationMs": 1}, *({"segs": [{"utf8": p}]} for p in pieces)]
    }


def subtitles(origin: str = "auto_generated", language: str = "en") -> dict[str, object]:
    return wrap({origin: {language: track("We're no strangers", "\n", "to love")}})


Handler = Callable[[httpx.Request], httpx.Response]


def bodies(requests: list[httpx.Request]) -> list[dict[str, object]]:
    return [json.loads(r.content) for r in requests]


def build(
    tmp_path: Path,
    handler: Handler,
    key: str | None = KEY,
    cap: int = 10_000,
    requests: list[httpx.Request] | None = None,
) -> tuple[DecodoProvider, UsageLedger]:
    def record(request: httpx.Request) -> httpx.Response:
        if requests is not None:
            requests.append(request)
        return handler(request)

    ledger = UsageLedger(tmp_path / "usage.json", cap, lambda: "2026-12")
    client = httpx.AsyncClient(transport=httpx.MockTransport(record))
    decodo = DecodoClient(client, SecretStr(key) if key else None, ledger)
    return DecodoProvider(decodo, ledger), ledger


def standard(request: httpx.Request) -> httpx.Response:
    target = json.loads(request.content)["target"]
    return httpx.Response(200, json=metadata() if target == "youtube_metadata" else subtitles())


# --- the client ---


async def test_the_key_goes_in_the_authorization_header_only(tmp_path: Path) -> None:
    requests: list[httpx.Request] = []
    provider, _ = build(tmp_path, standard, requests=requests)
    await provider.read(VIDEO_ID)
    for request in requests:
        assert request.headers["authorization"] == f"Bearer {KEY}"
        assert KEY not in str(request.url)
        assert KEY not in request.content.decode()
        assert request.url.path == "/v1/scrape"


async def test_no_key_fails_before_any_request(tmp_path: Path) -> None:
    requests: list[httpx.Request] = []
    provider, ledger = build(tmp_path, standard, key=None, requests=requests)
    with pytest.raises(SourceError, match="YOUTUBE_READER_DECODO_KEY"):
        await provider.read(VIDEO_ID)
    assert requests == []
    assert ledger.status().billed == 0


async def test_stops_at_the_monthly_cap_without_calling(tmp_path: Path) -> None:
    requests: list[httpx.Request] = []
    provider, _ = build(tmp_path, standard, cap=0, requests=requests)
    with pytest.raises(SourceError, match="monthly cap of 0"):
        await provider.read(VIDEO_ID)
    assert requests == []


async def test_a_failed_task_is_not_billed(tmp_path: Path) -> None:
    provider, ledger = build(
        tmp_path, lambda _: httpx.Response(200, json={"results": [], "status_code": 613})
    )
    with pytest.raises(SourceError, match="task failed, code 613"):
        await provider.read(VIDEO_ID)
    status = ledger.status()
    assert (status.billed, status.failed) == (0, 1)


async def test_http_errors_are_short_and_never_carry_the_key(tmp_path: Path) -> None:
    provider, ledger = build(tmp_path, lambda _: httpx.Response(401, text=f"bad {KEY}"))
    with pytest.raises(SourceError) as caught:
        await provider.read(VIDEO_ID)
    assert "HTTP 401" in str(caught.value)
    assert KEY not in str(caught.value)
    assert ledger.status().billed == 0


async def test_a_rate_limit_is_reported_and_not_retried(tmp_path: Path) -> None:
    requests: list[httpx.Request] = []
    provider, _ = build(
        tmp_path, lambda _: httpx.Response(429, headers={"Retry-After": "120"}), requests=requests
    )
    with pytest.raises(SourceError, match="rate-limiting"):
        await provider.read(VIDEO_ID)
    assert len(requests) == 1


async def test_a_network_failure_is_an_error(tmp_path: Path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("boom", request=request)

    provider, _ = build(tmp_path, handler)
    with pytest.raises(SourceError, match="ConnectError"):
        await provider.read(VIDEO_ID)


# --- the provider ---


async def test_reads_the_metadata_and_the_transcript(tmp_path: Path) -> None:
    provider, _ = build(tmp_path, standard)
    content = await provider.read(VIDEO_ID)
    assert content.provider is Provider.DECODO
    assert content.info.title == "Never Gonna Give You Up"
    assert content.info.channel == "Rick Astley"
    assert content.info.published == "2009-10-25"
    assert content.info.duration == "3:33"
    assert content.info.views == 1_500_000_000
    assert content.info.likes == 18_000_000
    assert content.info.comment_count == 2_000_000
    assert content.info.thumbnail_url == "https://i.ytimg.com/vi/x/sd.jpg"
    assert content.transcript == "We're no strangers to love"
    assert content.basis is Basis.TRANSCRIPT
    assert content.complete


async def test_reads_real_recorded_answers(tmp_path: Path) -> None:
    def recorded(request: httpx.Request) -> httpx.Response:
        target = json.loads(request.content)["target"]
        name = "decodo_metadata.json" if target == "youtube_metadata" else "decodo_subtitles.json"
        return httpx.Response(200, json=json.loads((FIXTURES / name).read_text()))

    requests: list[httpx.Request] = []
    provider, _ = build(tmp_path, recorded, requests=requests)
    content = await provider.read("jNQXAC9IVRw")
    assert content.info.title == "Me at the zoo"
    assert content.info.channel == "jawed"
    assert content.info.published == "2005-04-24"
    assert content.info.duration == "0:19"
    assert content.info.views == 450_750_693
    assert bodies(requests)[1]["subtitle_origin"] == "uploader_provided"
    assert bodies(requests)[1]["language_code"] == "en"
    # Each event is one caption line: the end of one and the start of the next are two words.
    assert content.transcript is not None
    assert content.transcript.startswith(
        "All right, so here we are, in front of the elephants the cool thing"
    )
    assert "long trunks and that's cool" in content.transcript
    assert [(c.start, c.title) for c in content.info.chapters] == [
        (0, "Intro"),
        (5, "The cool thing"),
        (17, "End"),
    ]
    assert [c.start for c in content.cues] == [1, 5, 7, 12, 14, 16]
    assert content.cues[0].text == "All right, so here we are, in front of the elephants"
    assert content.transcript == " ".join(c.text for c in content.cues)


def test_chapters_are_sorted_and_bad_or_single_ones_are_dropped() -> None:
    def chapters(value: object) -> list[tuple[int, str]]:
        meta = {"title": "T", "chapters": value}
        info, _ = parse_metadata(VIDEO_ID, {"results": meta})
        return [(c.start, c.title) for c in info.chapters]

    raw = [
        {"start_time": 60.5, "title": "Dos"},
        {"start_time": 0, "title": "Uno"},
        {"start_time": "x", "title": "Mal"},
        {"start_time": 90, "title": ""},
        "nope",
    ]
    assert chapters(raw) == [(0, "Uno"), (60, "Dos")]
    assert chapters([{"start_time": 0, "title": "Todo"}]) == []
    assert chapters(None) == []


async def test_two_requests_are_counted_and_billed(tmp_path: Path) -> None:
    requests: list[httpx.Request] = []
    provider, ledger = build(tmp_path, standard, requests=requests)
    content = await provider.read(VIDEO_ID)
    assert [b["target"] for b in bodies(requests)] == ["youtube_metadata", "youtube_subtitles"]
    assert bodies(requests)[0]["query"] == VIDEO_ID
    assert content.spent == 2
    assert ledger.status().billed == 2
    spend = provider.spend(content.spent)
    assert (spend.this_operation, spend.period_total, spend.remaining) == (2, 2, 9_998)
    assert spend.unit == "peticiones"


async def test_asks_for_the_generated_track_in_the_listed_language(tmp_path: Path) -> None:
    requests: list[httpx.Request] = []
    provider, _ = build(tmp_path, standard, requests=requests)
    await provider.read(VIDEO_ID)
    assert bodies(requests)[1] == {
        "target": "youtube_subtitles",
        "query": VIDEO_ID,
        "subtitle_origin": "auto_generated",
        "language_code": "en",
    }


async def test_a_track_the_uploader_wrote_wins_over_the_generated_one(tmp_path: Path) -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if json.loads(request.content)["target"] == "youtube_metadata":
            return httpx.Response(
                200,
                json=metadata(
                    user_subtitle_languages=["fr", "es"], generated_subtitle_languages=["en"]
                ),
            )
        return httpx.Response(200, json=subtitles("uploader_provided", "es"))

    provider, _ = build(tmp_path, handler, requests=requests)
    await provider.read(VIDEO_ID)
    assert bodies(requests)[1]["subtitle_origin"] == "uploader_provided"
    assert bodies(requests)[1]["language_code"] == "es"


async def test_no_transcript_skips_the_second_request(tmp_path: Path) -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json=metadata(is_transcript_available=False, generated_subtitle_languages=[]),
        )

    provider, ledger = build(tmp_path, handler, requests=requests)
    content = await provider.read(VIDEO_ID)
    assert len(requests) == 1
    assert content.transcript is None
    assert content.basis is Basis.DESCRIPTION_AND_COMMENTS
    assert content.spent == 1
    assert content.complete
    assert any("no tiene transcripción" in n for n in content.notes)
    assert any("comentarios" in n for n in content.notes)
    assert ledger.status().billed == 1


async def test_empty_subtitles_fall_back_without_failing(tmp_path: Path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if json.loads(request.content)["target"] == "youtube_metadata":
            return httpx.Response(200, json=metadata())
        return httpx.Response(200, json=wrap({"auto_generated": {"en": {"events": []}}}))

    provider, _ = build(tmp_path, handler)
    content = await provider.read(VIDEO_ID)
    assert content.transcript is None
    assert content.complete
    assert content.spent == 2


async def test_a_failed_subtitles_request_keeps_the_video_but_is_not_cached(tmp_path: Path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if json.loads(request.content)["target"] == "youtube_metadata":
            return httpx.Response(200, json=metadata())
        return httpx.Response(404)

    provider, ledger = build(tmp_path, handler)
    content = await provider.read(VIDEO_ID)
    assert content.info.title == "Never Gonna Give You Up"
    assert not content.complete
    assert any("HTTP 404" in n for n in content.notes)
    assert content.spent == 1
    assert ledger.status().billed == 1


async def test_a_video_without_metadata_is_an_error(tmp_path: Path) -> None:
    provider, _ = build(tmp_path, lambda _: httpx.Response(200, json=wrap({"results": {}})))
    with pytest.raises(SourceError, match="not found"):
        await provider.read(VIDEO_ID)


async def test_metadata_without_the_results_wrapper_is_still_read(tmp_path: Path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if json.loads(request.content)["target"] == "youtube_metadata":
            return httpx.Response(200, json=wrap({"title": "Flat", "uploader": "Chan"}))
        return httpx.Response(200, json=subtitles())

    provider, _ = build(tmp_path, handler)
    content = await provider.read(VIDEO_ID)
    assert content.info.title == "Flat"
    assert content.transcript == "We're no strangers to love"


# --- parsing ---


def test_subtitle_request_without_languages_listed_asks_for_the_default() -> None:
    assert subtitle_request(VIDEO_ID, {"is_transcript_available": True}) == {
        "target": "youtube_subtitles",
        "query": VIDEO_ID,
    }
    assert subtitle_request(VIDEO_ID, {"is_transcript_available": False}) is None


def test_subtitle_language_preference_is_spanish_then_english_then_first() -> None:
    def language(*langs: str) -> object:
        meta = {"generated_subtitle_languages": list(langs)}
        request = subtitle_request(VIDEO_ID, meta)
        return request["language_code"] if request else None

    assert language("en", "es") == "es"
    assert language("fr", "en") == "en"
    assert language("fr", "de") == "fr"


def test_transcript_text_joins_the_segments_and_collapses_spaces() -> None:
    content = {"auto_generated": {"en": track("hello  ", "\n", "wide", " world")}}
    assert parse_transcript(content, "en") == "hello wide world"


def test_a_requested_language_that_is_missing_falls_back_to_the_first_track() -> None:
    content = {"auto_generated": {"fr": track("bonjour")}}
    assert parse_transcript(content, "en") == "bonjour"


def test_transcript_parsing_survives_garbage() -> None:
    assert parse_transcript("nope") is None
    assert parse_transcript({"auto_generated": "x"}) is None
    assert parse_transcript({"auto_generated": {"en": {"events": [{"segs": "x"}]}}}) is None


@pytest.mark.parametrize(
    ("seconds", "expected"),
    [(213, "3:33"), (3723, "1:02:03"), (5, "0:05"), (-1, None), ("x", None), (True, None)],
)
def test_format_seconds(seconds: object, expected: str | None) -> None:
    assert format_seconds(seconds) == expected
