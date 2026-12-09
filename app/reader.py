"""One read: link -> video id -> cache or provider -> summary, with what it cost."""

import logging

from app.cache import FileCache
from app.models import ReadResult
from app.providers.base import VideoProvider
from app.summarizer import SummaryError, VideoSummarizer
from app.video_id import parse_video_id

logger = logging.getLogger(__name__)


class VideoReader:
    def __init__(
        self, provider: VideoProvider, summarizer: VideoSummarizer, cache: FileCache | None = None
    ) -> None:
        self._provider = provider
        self._summarizer = summarizer
        self._cache = cache

    async def read(self, url: str, use_cache: bool = True) -> ReadResult:
        """Read and summarize the video at ``url``.

        Raises ValueError (a bad link), ModelUnavailable (Ollama down: checked first, so no
        quota is spent) or SourceError (the provider failed). A summary that fails does not lose
        the video's data or the spend: it comes back with ``summary_error``.
        """
        video_id = parse_video_id(url)
        await self._summarizer.preflight()
        content = (
            self._cache.get(self._provider.name, video_id) if self._cache and use_cache else None
        )
        from_cache = content is not None
        if content is None:
            content = await self._provider.read(video_id)
            if self._cache:
                self._cache.put(content)
        spend = self._provider.spend(0 if from_cache else content.spent)
        try:
            summary = await self._summarizer.summarize(content)
        except SummaryError as error:
            logger.warning("no summary for %s: %s", video_id, error)
            return ReadResult(
                content=content,
                summary_error="No se pudo generar el resumen. ¿Ollama está corriendo?",
                spend=spend,
                from_cache=from_cache,
            )
        return ReadResult(content=content, summary=summary, spend=spend, from_cache=from_cache)
