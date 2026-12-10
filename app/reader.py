"""One read: link -> video id -> cache or provider -> summary, with what it cost."""

import logging

from app.cache import FileCache
from app.models import Detail, Language, ReadResult, VideoContent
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

    async def read(
        self,
        url: str,
        use_cache: bool = True,
        detail: Detail = Detail.BRIEF,
        language: Language = Language.SPANISH,
    ) -> ReadResult:
        """Read and summarize the video at ``url``, briefly or section by section, in ``language``.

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
        return await self._summarize(
            ReadResult(
                content=content,
                detail=detail,
                language=language,
                spend=spend,
                from_cache=from_cache,
            )
        )

    async def summarize_again(
        self, content: VideoContent, detail: Detail, language: Language = Language.SPANISH
    ) -> ReadResult:
        """Summarize what a past read kept, at ``detail``; the provider is not asked anything."""
        await self._summarizer.preflight()
        return await self._summarize(
            ReadResult(
                content=content,
                detail=detail,
                language=language,
                spend=self._provider.spend(0),
                from_history=True,
            )
        )

    async def _summarize(self, result: ReadResult) -> ReadResult:
        content, detail, language = result.content, result.detail, result.language
        try:
            if detail is Detail.DETAILED:
                detailed = await self._summarizer.summarize_detailed(content, language)
                return result.model_copy(update={"detailed": detailed})
            summary = await self._summarizer.summarize(content, language)
            return result.model_copy(update={"summary": summary})
        except SummaryError as error:
            logger.warning("no summary for %s: %s", content.info.id, error)
            return result.model_copy(
                update={"summary_error": "The summary could not be written. Is Ollama running?"}
            )
