"""Builds the reader for a provider: the HTTP client, the usage ledger and the providers."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import httpx

from app.cache import FileCache
from app.config import Provider, Settings
from app.decodo import DecodoClient
from app.http import USER_AGENT
from app.providers.base import VideoProvider
from app.providers.decodo import DecodoProvider
from app.providers.google import GoogleProvider
from app.reader import VideoReader
from app.summarizer import VideoSummarizer
from app.usage import UsageLedger, pacific_day, utc_month


def make_ledger(settings: Settings, provider: Provider) -> UsageLedger:
    """The usage count of a provider: Decodo per UTC month, Google per Pacific-time day."""
    path = settings.usage_path(provider)
    if provider is Provider.DECODO:
        return UsageLedger(path, settings.decodo_monthly_cap, utc_month)
    return UsageLedger(path, settings.google_daily_quota, pacific_day)


def build_provider(
    settings: Settings, provider: Provider, client: httpx.AsyncClient
) -> VideoProvider:
    ledger = make_ledger(settings, provider)
    if provider is Provider.DECODO:
        return DecodoProvider(DecodoClient(client, settings.decodo_key, ledger), ledger)
    return GoogleProvider(client, settings.google_api_key, ledger, settings.google_max_comments)


@asynccontextmanager
async def open_reader(settings: Settings, provider: Provider) -> AsyncIterator[VideoReader]:
    """A reader for ``provider``; its HTTP client is closed when the block ends."""
    async with httpx.AsyncClient(timeout=20.0, headers={"User-Agent": USER_AGENT}) as client:
        yield VideoReader(
            build_provider(settings, provider, client),
            VideoSummarizer(settings),
            FileCache(settings.cache_dir),
        )
