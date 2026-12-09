"""The Google provider against hand-made answers shaped like YouTube Data API v3's docs.

No real call has been made yet: these shapes come from Google's reference pages, not from a
recorded answer.
"""

from collections.abc import Callable
from pathlib import Path

import httpx
import pytest
from pydantic import SecretStr

from app.config import Provider
from app.errors import SourceError
from app.models import Basis
from app.providers.google import GoogleProvider, format_duration, parse_comments
from app.usage import UsageLedger

KEY = "AIza-secret-key-123"
VIDEO_ID = "dQw4w9WgXcQ"

VIDEO = {
    "items": [
        {
            "id": VIDEO_ID,
            "snippet": {
                "title": "Never Gonna Give You Up",
                "description": "The official video.",
                "channelTitle": "Rick Astley",
                "publishedAt": "2009-10-25T06:57:33Z",
                "thumbnails": {"medium": {"url": "https://i.ytimg.com/vi/x/mqdefault.jpg"}},
            },
            "contentDetails": {"duration": "PT3M33S"},
            "statistics": {"viewCount": "1500000000", "likeCount": "18000000"},
        }
    ]
}
COMMENTS = {
    "items": [
        {
            "snippet": {
                "topLevelComment": {
                    "snippet": {
                        "authorDisplayName": "Ana",
                        "textDisplay": "Classic.",
                        "likeCount": 12,
                    }
                }
            }
        },
        {"snippet": {"topLevelComment": {"snippet": {"textDisplay": "   "}}}},
    ]
}


def error_body(reason: str) -> dict[str, object]:
    return {"error": {"code": 403, "errors": [{"reason": reason}]}}


Handler = Callable[[httpx.Request], httpx.Response]


def provider(
    tmp_path: Path,
    handler: Handler,
    key: str | None = KEY,
    cap: int = 10_000,
    requests: list[httpx.Request] | None = None,
) -> tuple[GoogleProvider, UsageLedger]:
    def record(request: httpx.Request) -> httpx.Response:
        if requests is not None:
            requests.append(request)
        return handler(request)

    ledger = UsageLedger(tmp_path / "usage.json", cap, lambda: "2026-12-09")
    client = httpx.AsyncClient(transport=httpx.MockTransport(record))
    return GoogleProvider(client, SecretStr(key) if key else None, ledger), ledger


def happy(request: httpx.Request) -> httpx.Response:
    if request.url.path.endswith("/videos"):
        return httpx.Response(200, json=VIDEO)
    return httpx.Response(200, json=COMMENTS)


async def test_reads_the_video_and_its_comments(tmp_path: Path) -> None:
    google, _ = provider(tmp_path, happy)
    content = await google.read(VIDEO_ID)
    assert content.provider is Provider.GOOGLE
    assert content.info.title == "Never Gonna Give You Up"
    assert content.info.channel == "Rick Astley"
    assert content.info.published == "2009-10-25"
    assert content.info.views == 1_500_000_000
    assert content.info.likes == 18_000_000
    assert content.info.comment_count is None
    assert content.info.duration == "3:33"
    assert content.info.thumbnail_url == "https://i.ytimg.com/vi/x/mqdefault.jpg"
    assert content.info.url == f"https://www.youtube.com/watch?v={VIDEO_ID}"
    assert [(c.author, c.text, c.likes) for c in content.comments] == [("Ana", "Classic.", 12)]
    assert content.transcript is None
    assert content.basis is Basis.DESCRIPTION_AND_COMMENTS
    assert content.complete


async def test_costs_two_units_and_counts_them(tmp_path: Path) -> None:
    google, ledger = provider(tmp_path, happy)
    content = await google.read(VIDEO_ID)
    assert content.spent == 2
    assert ledger.status().billed == 2
    spend = google.spend(content.spent)
    assert (spend.this_operation, spend.period_total, spend.remaining) == (2, 2, 9_998)
    assert spend.period_label == "2026-12-09"


async def test_the_key_goes_in_a_header_never_in_the_url(tmp_path: Path) -> None:
    requests: list[httpx.Request] = []
    google, _ = provider(tmp_path, happy, requests=requests)
    await google.read(VIDEO_ID)
    assert len(requests) == 2
    for request in requests:
        assert request.headers["x-goog-api-key"] == KEY
        assert KEY not in str(request.url)


async def test_asks_for_the_top_comments(tmp_path: Path) -> None:
    requests: list[httpx.Request] = []
    google, _ = provider(tmp_path, happy, requests=requests)
    await google.read(VIDEO_ID)
    query = requests[1].url.params
    assert requests[1].url.path.endswith("/commentThreads")
    assert query["videoId"] == VIDEO_ID
    assert query["order"] == "relevance"
    assert query["textFormat"] == "plainText"
    assert query["maxResults"] == "50"


async def test_no_key_fails_before_any_request(tmp_path: Path) -> None:
    requests: list[httpx.Request] = []
    google, ledger = provider(tmp_path, happy, key=None, requests=requests)
    with pytest.raises(SourceError, match="YOUTUBE_READER_GOOGLE_API_KEY"):
        await google.read(VIDEO_ID)
    assert requests == []
    assert ledger.status().billed == 0


async def test_a_missing_video_is_an_error_and_still_counts_the_unit(tmp_path: Path) -> None:
    google, ledger = provider(tmp_path, lambda _: httpx.Response(200, json={"items": []}))
    with pytest.raises(SourceError, match="not found"):
        await google.read(VIDEO_ID)
    assert ledger.status().billed == 1


async def test_disabled_comments_are_not_an_error(tmp_path: Path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/videos"):
            return httpx.Response(200, json=VIDEO)
        return httpx.Response(403, json=error_body("commentsDisabled"))

    google, ledger = provider(tmp_path, handler)
    content = await google.read(VIDEO_ID)
    assert content.comments == []
    assert content.complete
    assert any("desactivados" in note for note in content.notes)
    assert content.spent == 2
    assert ledger.status().billed == 2


async def test_a_failed_comments_call_keeps_the_video_but_is_not_cached(tmp_path: Path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/videos"):
            return httpx.Response(200, json=VIDEO)
        return httpx.Response(500, json={})

    google, _ = provider(tmp_path, handler)
    content = await google.read(VIDEO_ID)
    assert content.info.title == "Never Gonna Give You Up"
    assert not content.complete
    assert any("HTTP 500" in note for note in content.notes)


async def test_quota_errors_are_not_counted_and_name_the_reason(tmp_path: Path) -> None:
    google, ledger = provider(
        tmp_path, lambda _: httpx.Response(403, json=error_body("quotaExceeded"))
    )
    with pytest.raises(SourceError, match="HTTP 403: quotaExceeded"):
        await google.read(VIDEO_ID)
    status = ledger.status()
    assert (status.billed, status.failed) == (0, 1)


async def test_other_errors_count_one_unit(tmp_path: Path) -> None:
    google, ledger = provider(
        tmp_path, lambda _: httpx.Response(400, json=error_body("keyInvalid"))
    )
    with pytest.raises(SourceError, match="keyInvalid"):
        await google.read(VIDEO_ID)
    assert ledger.status().billed == 1


async def test_errors_never_carry_the_key(tmp_path: Path) -> None:
    google, _ = provider(tmp_path, lambda _: httpx.Response(400, text=f"bad {KEY}"))
    with pytest.raises(SourceError) as caught:
        await google.read(VIDEO_ID)
    assert KEY not in str(caught.value)


async def test_a_network_failure_is_an_error_and_not_billed(tmp_path: Path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("boom", request=request)

    google, ledger = provider(tmp_path, handler)
    with pytest.raises(SourceError, match="ConnectError"):
        await google.read(VIDEO_ID)
    status = ledger.status()
    assert (status.billed, status.failed) == (0, 1)


async def test_stops_before_going_over_the_daily_quota(tmp_path: Path) -> None:
    requests: list[httpx.Request] = []
    google, ledger = provider(tmp_path, happy, cap=0, requests=requests)
    with pytest.raises(SourceError, match="daily quota of 0"):
        await google.read(VIDEO_ID)
    assert requests == []
    assert ledger.status().billed == 0


async def test_a_quota_that_runs_out_before_the_comments_keeps_the_video(tmp_path: Path) -> None:
    requests: list[httpx.Request] = []
    google, ledger = provider(tmp_path, happy, cap=1, requests=requests)
    content = await google.read(VIDEO_ID)
    # The first unit (videos.list) fit; the comments call did not and was never sent.
    assert len(requests) == 1
    assert ledger.status().billed == 1
    assert content.spent == 1
    assert not content.complete
    assert any("daily quota" in note for note in content.notes)


async def test_an_unreadable_answer_is_an_error(tmp_path: Path) -> None:
    google, _ = provider(tmp_path, lambda _: httpx.Response(200, text="<html>"))
    with pytest.raises(SourceError, match="unreadable"):
        await google.read(VIDEO_ID)


@pytest.mark.parametrize(
    ("iso", "expected"),
    [
        ("PT17M37S", "17:37"),
        ("PT1H2M3S", "1:02:03"),
        ("PT45S", "0:45"),
        ("P0D", None),
        (None, None),
    ],
)
def test_format_duration(iso: str | None, expected: str | None) -> None:
    assert format_duration(iso) == expected


def test_comments_without_text_are_dropped() -> None:
    assert parse_comments({"items": [{}, {"snippet": {}}]}) == []
    assert parse_comments("nope") == []
