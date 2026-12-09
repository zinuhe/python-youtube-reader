"""A local count of what a provider has used, per period, in a JSON file.

``{"2026-12": {"billed": 6, "failed": 3}}``: ``billed`` is what counts against the provider's cap
(Decodo requests that returned a page, Google quota units) and ``failed`` what did not (a Decodo
task that failed is not billed). The count is local and approximate: the provider's own panel
(Decodo dashboard, Google Cloud Console) is the real figure.
"""

import json
import os
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

# YouTube resets its daily quota at midnight Pacific time.
PACIFIC = ZoneInfo("America/Los_Angeles")


def utc_month() -> str:
    return datetime.now(UTC).strftime("%Y-%m")


def pacific_day() -> str:
    return datetime.now(PACIFIC).strftime("%Y-%m-%d")


@dataclass(frozen=True)
class UsageStatus:
    period: str
    billed: int
    failed: int
    cap: int

    @property
    def remaining(self) -> int:
        return max(0, self.cap - self.billed)


class UsageLedger:
    def __init__(self, path: Path, cap: int, period: Callable[[], str]) -> None:
        self._path = path
        self._cap = cap
        self._period = period

    def _read(self) -> dict[str, dict[str, int]]:
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
        except OSError, ValueError:
            return {}
        return data if isinstance(data, dict) else {}

    def status(self) -> UsageStatus:
        period = self._period()
        entry = self._read().get(period, {})
        return UsageStatus(
            period=period,
            billed=int(entry.get("billed", 0)),
            failed=int(entry.get("failed", 0)),
            cap=self._cap,
        )

    def has_room(self, amount: int) -> bool:
        """True if ``amount`` more still fits under the cap."""
        return self.status().billed + amount <= self._cap

    def record(self, amount: int = 1, *, billed: bool = True) -> None:
        data = self._read()
        entry = data.setdefault(self._period(), {"billed": 0, "failed": 0})
        field = "billed" if billed else "failed"
        entry[field] = int(entry.get(field, 0)) + amount
        self._path.parent.mkdir(parents=True, exist_ok=True)
        handle, temp = tempfile.mkstemp(dir=self._path.parent, suffix=".tmp")
        try:
            with os.fdopen(handle, "w", encoding="utf-8") as file:
                json.dump(data, file, indent=2)
            os.replace(temp, self._path)
        except OSError:
            Path(temp).unlink(missing_ok=True)
            raise
