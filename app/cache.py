import os
import tempfile
import time
from datetime import timedelta
from pathlib import Path

from pydantic import ValidationError

from app.config import Provider
from app.models import VideoContent

DEFAULT_TTL = timedelta(days=7)


class FileCache:
    """JSON files under ``root/<provider>/<video id>.json``.

    An entry older than ``ttl`` (by file mtime) is ignored. A read that is not complete is never
    stored, so a transient failure is tried again next time. The video id was checked by
    ``parse_video_id`` (11 safe characters), so it is safe as a file name.
    """

    def __init__(self, root: Path, ttl: timedelta = DEFAULT_TTL) -> None:
        self._root = root
        self._ttl = ttl

    def _path(self, provider: Provider, video_id: str) -> Path:
        return self._root / provider.value / f"{video_id}.json"

    def get(self, provider: Provider, video_id: str) -> VideoContent | None:
        path = self._path(provider, video_id)
        try:
            if time.time() - path.stat().st_mtime > self._ttl.total_seconds():
                return None
            return VideoContent.model_validate_json(path.read_text(encoding="utf-8"))
        except OSError, ValidationError, ValueError:
            return None

    def put(self, content: VideoContent) -> None:
        if not content.complete:
            return
        path = self._path(content.provider, content.info.id)
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as tmp:
                tmp.write(content.model_dump_json())
            Path(tmp_name).replace(path)
        except BaseException:
            Path(tmp_name).unlink(missing_ok=True)
            raise
