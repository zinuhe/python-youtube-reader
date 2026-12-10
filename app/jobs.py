"""Reads that run in the background, so the page can show progress without JavaScript.

Every finished read is kept in the history (summary or not); a failure to save it is logged and
does not hide the result. A running read can be stopped: its task is cancelled, which closes the
connection to the provider or to Ollama (Ollama stops generating when the client goes away).
"""

import asyncio
import logging
import re
import uuid
from collections.abc import Awaitable, Callable
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from enum import StrEnum

from app.config import Provider
from app.errors import YoutubeReaderError
from app.history import HistoryStore
from app.models import Detail, Language, ReadResult, VideoContent
from app.reader import VideoReader
from app.video_id import parse_video_id

logger = logging.getLogger(__name__)

# Opens a reader for a provider and closes whatever it opened (HTTP client) afterwards.
ReaderFactory = Callable[[Provider], AbstractAsyncContextManager[VideoReader]]

_JOB_ID = re.compile(r"^[0-9a-f]{32}$")
MAX_JOBS = 50
UNEXPECTED = "Unexpected error; see the terminal's log."


class JobStatus(StrEnum):
    RUNNING = "running"
    DONE = "done"
    FAILED = "failed"
    CANCELLED = "cancelled"


@dataclass
class Job:
    id: str
    url: str
    provider: Provider
    detail: Detail = Detail.BRIEF
    language: Language = Language.SPANISH
    status: JobStatus = JobStatus.RUNNING
    result: ReadResult | None = None
    error: str | None = None
    # The row the result was saved as in the history.
    history_id: int | None = None


class JobStore:
    def __init__(
        self, factory: ReaderFactory, history: HistoryStore, max_jobs: int = MAX_JOBS
    ) -> None:
        self._factory = factory
        self._history = history
        self._max_jobs = max_jobs
        self._jobs: dict[str, Job] = {}
        self._tasks: dict[str, asyncio.Task[None]] = {}

    def start(
        self,
        url: str,
        provider: Provider,
        use_cache: bool = True,
        detail: Detail = Detail.BRIEF,
        language: Language = Language.SPANISH,
    ) -> Job:
        """Start a read; raises ValueError at once for a link that is not a YouTube video."""
        parse_video_id(url)
        job = self._new(url.strip(), provider, detail, language)
        return self._launch(
            job, lambda reader: reader.read(job.url, use_cache, job.detail, job.language)
        )

    def start_again(
        self, content: VideoContent, detail: Detail, language: Language = Language.SPANISH
    ) -> Job:
        """Summarize a kept read again at ``detail`` and ``language``, without the provider."""
        job = self._new(content.info.url, content.provider, detail, language)
        return self._launch(job, lambda reader: reader.summarize_again(content, detail, language))

    def _new(self, url: str, provider: Provider, detail: Detail, language: Language) -> Job:
        self._forget_old()
        job = Job(id=uuid.uuid4().hex, url=url, provider=provider, detail=detail, language=language)
        self._jobs[job.id] = job
        return job

    def _launch(self, job: Job, work: Callable[[VideoReader], Awaitable[ReadResult]]) -> Job:
        task = asyncio.create_task(self._run(job, work))
        self._tasks[job.id] = task
        task.add_done_callback(lambda _: self._tasks.pop(job.id, None))
        return job

    def cancel(self, job_id: str) -> Job | None:
        """Stop a running read; a finished one is left as it is. None if there is no such job."""
        job = self.get(job_id)
        task = self._tasks.get(job_id)
        # cancel() is False when the task has just finished: then its result stands. Marked now,
        # so the page shows it at once, before the task has unwound.
        if job is not None and job.status is JobStatus.RUNNING and task and task.cancel():
            job.status = JobStatus.CANCELLED
        return job

    def get(self, job_id: str) -> Job | None:
        return self._jobs.get(job_id) if _JOB_ID.match(job_id) else None

    async def join(self) -> None:
        """Wait until every running read has finished (used by tests)."""
        await asyncio.gather(*self._tasks.values(), return_exceptions=True)

    async def _run(self, job: Job, work: Callable[[VideoReader], Awaitable[ReadResult]]) -> None:
        try:
            async with self._factory(job.provider) as reader:
                job.result = await work(reader)
            job.history_id = await self._save(job.result)
            job.status = JobStatus.DONE
        except asyncio.CancelledError:
            job.status = JobStatus.CANCELLED
            raise
        except (YoutubeReaderError, ValueError) as error:
            job.error = str(error)
            job.status = JobStatus.FAILED
        except Exception:
            logger.exception("unexpected error reading %s", job.url)
            job.error = UNEXPECTED
            job.status = JobStatus.FAILED

    async def _save(self, result: ReadResult) -> int | None:
        try:
            return await asyncio.to_thread(self._history.add, result)
        except Exception:
            logger.exception("could not save %s in the history", result.content.info.id)
            return None

    def _forget_old(self) -> None:
        """Drop the oldest finished jobs once there are too many; running ones stay."""
        for job_id in list(self._jobs):
            if len(self._jobs) < self._max_jobs:
                return
            if self._jobs[job_id].status is not JobStatus.RUNNING:
                del self._jobs[job_id]
