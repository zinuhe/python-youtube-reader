from datetime import UTC, datetime
from pathlib import Path

import pytest

from app import usage
from app.usage import UsageLedger


def ledger(path: Path, cap: int = 10, period: str = "2026-12") -> UsageLedger:
    return UsageLedger(path, cap, lambda: period)


def test_starts_empty(tmp_path: Path) -> None:
    status = ledger(tmp_path / "u.json").status()
    assert (status.billed, status.failed, status.remaining) == (0, 0, 10)
    assert status.period == "2026-12"


def test_records_billed_and_failed_apart(tmp_path: Path) -> None:
    led = ledger(tmp_path / "u.json")
    led.record(2)
    led.record(billed=False)
    status = led.status()
    assert (status.billed, status.failed, status.remaining) == (2, 1, 8)


def test_the_count_survives_a_new_ledger(tmp_path: Path) -> None:
    ledger(tmp_path / "u.json").record(3)
    assert ledger(tmp_path / "u.json").status().billed == 3


def test_each_period_counts_on_its_own(tmp_path: Path) -> None:
    ledger(tmp_path / "u.json", period="2026-11").record(7)
    assert ledger(tmp_path / "u.json", period="2026-12").status().billed == 0
    assert ledger(tmp_path / "u.json", period="2026-11").status().billed == 7


def test_has_room_stops_exactly_at_the_cap(tmp_path: Path) -> None:
    led = ledger(tmp_path / "u.json", cap=3)
    led.record(2)
    assert led.has_room(1)
    assert not led.has_room(2)


def test_failed_do_not_use_up_the_cap(tmp_path: Path) -> None:
    led = ledger(tmp_path / "u.json", cap=1)
    led.record(5, billed=False)
    assert led.has_room(1)


def test_a_broken_file_reads_as_empty(tmp_path: Path) -> None:
    path = tmp_path / "u.json"
    path.write_text("not json")
    assert ledger(path).status().billed == 0
    ledger(path).record()
    assert ledger(path).status().billed == 1


def test_creates_the_folder(tmp_path: Path) -> None:
    led = ledger(tmp_path / "deep" / "u.json")
    led.record()
    assert led.status().billed == 1


def test_pacific_day_is_not_the_utc_day(monkeypatch: pytest.MonkeyPatch) -> None:
    class Clock(datetime):
        @classmethod
        def now(cls, tz: object = None) -> Clock:
            # 2026-12-10 03:00 UTC is still 2026-12-09 in Pacific time.
            return cls(2026, 12, 10, 3, 0, tzinfo=UTC).astimezone(tz)  # type: ignore[arg-type]

    monkeypatch.setattr(usage, "datetime", Clock)
    assert usage.pacific_day() == "2026-12-09"
    assert usage.utc_month() == "2026-12"
    assert usage.PACIFIC.key == "America/Los_Angeles"
