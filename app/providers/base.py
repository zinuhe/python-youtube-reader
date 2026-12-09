from abc import ABC, abstractmethod

from app.config import Provider
from app.models import Spend, VideoContent
from app.usage import UsageLedger


class VideoProvider(ABC):
    """Reads one video's data; the two implementations count what they spend in a ledger."""

    name: Provider
    # What the ledger counts for this provider, as shown to the reader.
    unit: str

    def __init__(self, ledger: UsageLedger) -> None:
        self._ledger = ledger

    @abstractmethod
    async def read(self, video_id: str) -> VideoContent:
        """The video's data; raises SourceError when it cannot be read."""

    def spend(self, this_operation: int) -> Spend:
        """What this provider has cost: ``this_operation`` and the current period's total."""
        status = self._ledger.status()
        return Spend(
            provider=self.name,
            unit=self.unit,
            this_operation=this_operation,
            period_label=status.period,
            period_total=status.billed,
            cap=status.cap,
        )
