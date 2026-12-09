"""Reads that run in the background, so the page can show progress without JavaScript."""

import asyncio
import logging
import re
import uuid
from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from enum import StrEnum

from app.config import Provider
from app.errors import YoutubeReaderError
from app.models import ReadResult
from app.reader import VideoReader
from app.video_id import parse_video_id

logger = logging.getLogger(__name__)

# Opens a reader for a provider and closes whatever it opened (HTTP client) afterwards.
ReaderFactory = Callable[[Provider], AbstractAsyncContextManager[VideoReader]]

_JOB_ID = re.compile(r"^[0-9a-f]{32}$")
MAX_JOBS = 50
UNEXPECTED = "Error inesperado; revisa el registro de la terminal."


class JobStatus(StrEnum):
    RUNNING = "running"
    DONE = "done"
    FAILED = "failed"


@dataclass
class Job:
    id: str
    url: str
    provider: Provider
    status: JobStatus = JobStatus.RUNNING
    result: ReadResult | None = None
    error: str | None = None


class JobStore:
    def __init__(self, factory: ReaderFactory, max_jobs: int = MAX_JOBS) -> None:
        self._factory = factory
        self._max_jobs = max_jobs
        self._jobs: dict[str, Job] = {}
        self._tasks: set[asyncio.Task[None]] = set()

    def start(self, url: str, provider: Provider, use_cache: bool = True) -> Job:
        """Start a read; raises ValueError at once for a link that is not a YouTube video."""
        parse_video_id(url)
        self._forget_old()
        job = Job(id=uuid.uuid4().hex, url=url.strip(), provider=provider)
        self._jobs[job.id] = job
        task = asyncio.create_task(self._run(job, use_cache))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return job

    def get(self, job_id: str) -> Job | None:
        return self._jobs.get(job_id) if _JOB_ID.match(job_id) else None

    async def join(self) -> None:
        """Wait until every running read has finished (used by tests)."""
        await asyncio.gather(*self._tasks)

    async def _run(self, job: Job, use_cache: bool) -> None:
        try:
            async with self._factory(job.provider) as reader:
                job.result = await reader.read(job.url, use_cache)
            job.status = JobStatus.DONE
        except (YoutubeReaderError, ValueError) as error:
            job.error = str(error)
            job.status = JobStatus.FAILED
        except Exception:
            logger.exception("unexpected error reading %s", job.url)
            job.error = UNEXPECTED
            job.status = JobStatus.FAILED

    def _forget_old(self) -> None:
        """Drop the oldest finished jobs once there are too many; running ones stay."""
        for job_id in list(self._jobs):
            if len(self._jobs) < self._max_jobs:
                return
            if self._jobs[job_id].status is not JobStatus.RUNNING:
                del self._jobs[job_id]
