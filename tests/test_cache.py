import os
import time
from datetime import timedelta
from pathlib import Path

from app.cache import FileCache
from app.config import Provider
from app.models import Comment, VideoContent, VideoInfo


def content(provider: Provider = Provider.DECODO, complete: bool = True) -> VideoContent:
    return VideoContent(
        provider=provider,
        info=VideoInfo(id="dQw4w9WgXcQ", title="T", channel="C", url="https://youtu.be/x"),
        transcript="hello",
        comments=[Comment(author="a", text="b", likes=1)],
        spent=2,
        complete=complete,
    )


def test_round_trip(tmp_path: Path) -> None:
    cache = FileCache(tmp_path)
    cache.put(content())
    assert cache.get(Provider.DECODO, "dQw4w9WgXcQ") == content()


def test_providers_do_not_share_entries(tmp_path: Path) -> None:
    cache = FileCache(tmp_path)
    cache.put(content(Provider.DECODO))
    assert cache.get(Provider.GOOGLE, "dQw4w9WgXcQ") is None


def test_miss(tmp_path: Path) -> None:
    assert FileCache(tmp_path).get(Provider.DECODO, "dQw4w9WgXcQ") is None


def test_incomplete_reads_are_not_stored(tmp_path: Path) -> None:
    cache = FileCache(tmp_path)
    cache.put(content(complete=False))
    assert cache.get(Provider.DECODO, "dQw4w9WgXcQ") is None


def test_old_entries_are_ignored(tmp_path: Path) -> None:
    cache = FileCache(tmp_path, ttl=timedelta(days=7))
    cache.put(content())
    path = tmp_path / "decodo" / "dQw4w9WgXcQ.json"
    old = time.time() - 8 * 86400
    os.utime(path, (old, old))
    assert cache.get(Provider.DECODO, "dQw4w9WgXcQ") is None


def test_a_corrupt_entry_is_a_miss(tmp_path: Path) -> None:
    cache = FileCache(tmp_path)
    cache.put(content())
    (tmp_path / "decodo" / "dQw4w9WgXcQ.json").write_text("{broken")
    assert cache.get(Provider.DECODO, "dQw4w9WgXcQ") is None
