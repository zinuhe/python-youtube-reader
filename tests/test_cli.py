from pathlib import Path

import httpx
import pytest
from typer.testing import CliRunner

from app import cli
from app.cache import FileCache
from app.config import Provider, Settings
from app.factory import build_provider, make_ledger, open_reader
from app.providers.decodo import DecodoProvider
from app.providers.google import GoogleProvider
from app.usage import pacific_day, utc_month

runner = CliRunner()


def test_usage_lists_both_providers(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("YOUTUBE_READER_DATA_DIR", str(tmp_path))
    settings = Settings()
    make_ledger(settings, Provider.DECODO).record(14)
    make_ledger(settings, Provider.DECODO).record(billed=False)
    make_ledger(settings, Provider.GOOGLE).record(3)
    result = runner.invoke(cli.app, ["usage"])
    assert result.exit_code == 0
    assert f"decodo: 14 de 10000 peticiones ({utc_month()}); 1 fallidas sin cobro; quedan 9986" in (
        result.output
    )
    assert f"google: 3 de 10000 unidades ({pacific_day()}); 0 fallidas sin cobro; quedan 9997" in (
        result.output
    )


def test_web_listens_on_localhost_only(monkeypatch: pytest.MonkeyPatch) -> None:
    started: dict[str, object] = {}

    def fake_run(app: object, **options: object) -> None:
        started.update(options)

    monkeypatch.setattr(cli.uvicorn, "run", fake_run)
    result = runner.invoke(cli.app, ["web", "--port", "9001"])
    assert result.exit_code == 0
    assert started["host"] == "127.0.0.1"
    assert started["port"] == 9001


def test_each_provider_has_its_own_period_and_cap(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path, decodo_monthly_cap=7, google_daily_quota=9)
    assert make_ledger(settings, Provider.DECODO).status().cap == 7
    assert make_ledger(settings, Provider.GOOGLE).status().cap == 9
    assert make_ledger(settings, Provider.DECODO).status().period == utc_month()
    assert make_ledger(settings, Provider.GOOGLE).status().period == pacific_day()


async def test_the_factory_builds_the_chosen_provider(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path)
    async with httpx.AsyncClient() as client:
        assert isinstance(build_provider(settings, Provider.DECODO, client), DecodoProvider)
        assert isinstance(build_provider(settings, Provider.GOOGLE, client), GoogleProvider)


async def test_open_reader_closes_its_client_and_uses_the_cache_dir(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path)
    async with open_reader(settings, Provider.GOOGLE) as reader:
        assert isinstance(reader._cache, FileCache)
        client = reader._provider._client  # type: ignore[attr-defined]
        assert not client.is_closed
    assert client.is_closed
