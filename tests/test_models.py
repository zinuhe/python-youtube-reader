import pytest
from pydantic import ValidationError

from app.config import Provider
from app.models import Basis, Spend, VideoContent, VideoInfo, VideoSummary

INFO = VideoInfo(id="dQw4w9WgXcQ", title="T", channel="C", url="https://youtu.be/x")


def test_basis_is_the_transcript_when_there_is_one() -> None:
    with_text = VideoContent(provider=Provider.DECODO, info=INFO, transcript="hi")
    without = VideoContent(provider=Provider.GOOGLE, info=INFO)
    assert with_text.basis is Basis.TRANSCRIPT
    assert without.basis is Basis.DESCRIPTION_AND_COMMENTS


def test_an_empty_transcript_is_not_a_transcript() -> None:
    assert VideoContent(provider=Provider.DECODO, info=INFO, transcript="").basis is (
        Basis.DESCRIPTION_AND_COMMENTS
    )


def test_summary_needs_a_key_point() -> None:
    with pytest.raises(ValidationError):
        VideoSummary(summary="x", key_points=[])


def test_remaining_never_goes_below_zero() -> None:
    spend = Spend(
        provider=Provider.GOOGLE,
        unit="unidades",
        this_operation=2,
        period_label="2026-12-09",
        period_total=10_002,
        cap=10_000,
    )
    assert spend.remaining == 0
