from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

import pytest

from app.config import Provider
from app.errors import SourceError
from app.jobs import UNEXPECTED, JobStatus, JobStore
from app.reader import VideoReader
from tests.fakes import VIDEO_URL, FakeProvider, fake_factory, make_ledger


async def test_a_job_runs_to_done_with_its_result(tmp_path: Path) -> None:
    store = JobStore(fake_factory(tmp_path))
    job = store.start(VIDEO_URL, Provider.DECODO)
    assert job.status is JobStatus.RUNNING
    await store.join()
    assert job.status is JobStatus.DONE
    assert job.result is not None
    assert job.result.spend.this_operation == 2
    assert store.get(job.id) is job


async def test_a_bad_link_is_refused_at_once(tmp_path: Path) -> None:
    store = JobStore(fake_factory(tmp_path))
    with pytest.raises(ValueError):
        store.start("https://example.com/x", Provider.DECODO)


async def test_a_provider_error_fails_the_job_with_its_message(tmp_path: Path) -> None:
    provider = FakeProvider(make_ledger(tmp_path), error=SourceError("decodo", "no key"))
    store = JobStore(fake_factory(tmp_path, provider))
    job = store.start(VIDEO_URL, Provider.DECODO)
    await store.join()
    assert job.status is JobStatus.FAILED
    assert job.error == "decodo: no key"


async def test_an_unexpected_error_hides_its_detail(tmp_path: Path) -> None:
    @asynccontextmanager
    async def factory(_: Provider) -> AsyncIterator[VideoReader]:
        raise RuntimeError("secret internals")
        yield  # pragma: no cover

    store = JobStore(factory)
    job = store.start(VIDEO_URL, Provider.DECODO)
    await store.join()
    assert job.status is JobStatus.FAILED
    assert job.error == UNEXPECTED
    assert "secret" not in (job.error or "")


async def test_the_factory_gets_the_chosen_provider(tmp_path: Path) -> None:
    seen: list[Provider] = []
    inner = fake_factory(tmp_path)

    @asynccontextmanager
    async def factory(provider: Provider) -> AsyncIterator[VideoReader]:
        seen.append(provider)
        async with inner(provider) as reader:
            yield reader

    store = JobStore(factory)
    store.start(VIDEO_URL, Provider.GOOGLE)
    await store.join()
    assert seen == [Provider.GOOGLE]


async def test_unknown_or_malformed_ids_are_not_found(tmp_path: Path) -> None:
    store = JobStore(fake_factory(tmp_path))
    assert store.get("../../etc/passwd") is None
    assert store.get("0" * 32) is None


async def test_old_finished_jobs_are_forgotten(tmp_path: Path) -> None:
    store = JobStore(fake_factory(tmp_path), max_jobs=2)
    first = store.start(VIDEO_URL, Provider.DECODO)
    await store.join()
    second = store.start(VIDEO_URL, Provider.DECODO)
    await store.join()
    third = store.start(VIDEO_URL, Provider.DECODO)
    await store.join()
    assert store.get(first.id) is None
    assert store.get(second.id) is second
    assert store.get(third.id) is third
