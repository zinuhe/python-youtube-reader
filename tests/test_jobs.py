import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

import pytest

from app.config import Provider
from app.errors import SourceError
from app.history import HistoryStore
from app.jobs import UNEXPECTED, JobStatus, JobStore
from app.models import Detail
from app.reader import VideoReader
from tests.fakes import VIDEO_URL, FakeProvider, fake_factory, make_history, make_ledger


async def test_a_job_runs_to_done_with_its_result(tmp_path: Path) -> None:
    store = JobStore(fake_factory(tmp_path), make_history(tmp_path))
    job = store.start(VIDEO_URL, Provider.DECODO)
    assert job.status is JobStatus.RUNNING
    await store.join()
    assert job.status is JobStatus.DONE
    assert job.result is not None
    assert job.result.spend.this_operation == 2
    assert store.get(job.id) is job


async def test_a_bad_link_is_refused_at_once(tmp_path: Path) -> None:
    store = JobStore(fake_factory(tmp_path), make_history(tmp_path))
    with pytest.raises(ValueError):
        store.start("https://example.com/x", Provider.DECODO)


async def test_a_provider_error_fails_the_job_with_its_message(tmp_path: Path) -> None:
    provider = FakeProvider(make_ledger(tmp_path), error=SourceError("decodo", "no key"))
    store = JobStore(fake_factory(tmp_path, provider), make_history(tmp_path))
    job = store.start(VIDEO_URL, Provider.DECODO)
    await store.join()
    assert job.status is JobStatus.FAILED
    assert job.error == "decodo: no key"


async def test_an_unexpected_error_hides_its_detail(tmp_path: Path) -> None:
    @asynccontextmanager
    async def factory(_: Provider) -> AsyncIterator[VideoReader]:
        raise RuntimeError("secret internals")
        yield  # pragma: no cover

    store = JobStore(factory, make_history(tmp_path))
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

    store = JobStore(factory, make_history(tmp_path))
    store.start(VIDEO_URL, Provider.GOOGLE)
    await store.join()
    assert seen == [Provider.GOOGLE]


async def test_unknown_or_malformed_ids_are_not_found(tmp_path: Path) -> None:
    store = JobStore(fake_factory(tmp_path), make_history(tmp_path))
    assert store.get("../../etc/passwd") is None
    assert store.get("0" * 32) is None


async def test_old_finished_jobs_are_forgotten(tmp_path: Path) -> None:
    store = JobStore(fake_factory(tmp_path), make_history(tmp_path), max_jobs=2)
    first = store.start(VIDEO_URL, Provider.DECODO)
    await store.join()
    second = store.start(VIDEO_URL, Provider.DECODO)
    await store.join()
    third = store.start(VIDEO_URL, Provider.DECODO)
    await store.join()
    assert store.get(first.id) is None
    assert store.get(second.id) is second
    assert store.get(third.id) is third


async def test_every_finished_read_is_saved_in_the_history(tmp_path: Path) -> None:
    history = make_history(tmp_path)
    store = JobStore(fake_factory(tmp_path), history)
    job = store.start(VIDEO_URL, Provider.DECODO, detail=Detail.DETAILED)
    await store.join()
    assert job.history_id is not None
    entry = history.get(job.history_id)
    assert entry is not None
    assert entry.result == job.result


async def test_a_failed_read_saves_nothing(tmp_path: Path) -> None:
    history = make_history(tmp_path)
    provider = FakeProvider(make_ledger(tmp_path), error=SourceError("decodo", "no key"))
    store = JobStore(fake_factory(tmp_path, provider), history)
    job = store.start(VIDEO_URL, Provider.DECODO)
    await store.join()
    assert job.history_id is None
    assert history.search().total == 0


async def test_a_history_that_cannot_save_does_not_hide_the_result(tmp_path: Path) -> None:
    class Broken(HistoryStore):
        def add(self, *args: object, **kwargs: object) -> int:
            raise OSError("disk full")

    store = JobStore(fake_factory(tmp_path), Broken(tmp_path / "history.db"))
    job = store.start(VIDEO_URL, Provider.DECODO)
    await store.join()
    assert job.status is JobStatus.DONE
    assert job.history_id is None


async def test_summarizing_again_does_not_ask_the_provider(tmp_path: Path) -> None:
    history = make_history(tmp_path)
    provider = FakeProvider(make_ledger(tmp_path))
    store = JobStore(fake_factory(tmp_path, provider), history)
    first = store.start(VIDEO_URL, Provider.DECODO)
    await store.join()
    assert first.result is not None
    again = store.start_again(first.result.content, Detail.DETAILED)
    await store.join()
    assert provider.calls == 1
    assert again.result is not None
    assert again.result.from_history
    assert again.result.detailed is not None
    assert again.result.spend.this_operation == 0
    assert again.history_id is not None and again.history_id != first.history_id


def slow_factory(tmp_path: Path, provider: FakeProvider | None = None):  # type: ignore[no-untyped-def]
    inner = fake_factory(tmp_path, provider)

    @asynccontextmanager
    async def factory(chosen: Provider) -> AsyncIterator[VideoReader]:
        await asyncio.sleep(5)
        async with inner(chosen) as reader:
            yield reader

    return factory


async def test_a_running_read_can_be_stopped(tmp_path: Path) -> None:
    history = make_history(tmp_path)
    provider = FakeProvider(make_ledger(tmp_path))
    store = JobStore(slow_factory(tmp_path, provider), history)
    job = store.start(VIDEO_URL, Provider.DECODO)
    await asyncio.sleep(0)
    assert store.cancel(job.id) is job
    assert job.status is JobStatus.CANCELLED
    await asyncio.wait_for(store.join(), timeout=1)
    assert job.status is JobStatus.CANCELLED
    assert job.result is None
    assert provider.calls == 0
    assert history.search().total == 0


async def test_stopping_a_finished_or_unknown_job_changes_nothing(tmp_path: Path) -> None:
    store = JobStore(fake_factory(tmp_path), make_history(tmp_path))
    job = store.start(VIDEO_URL, Provider.DECODO)
    await store.join()
    assert store.cancel(job.id) is job
    assert job.status is JobStatus.DONE
    assert store.cancel("0" * 32) is None
    assert store.cancel("../x") is None
