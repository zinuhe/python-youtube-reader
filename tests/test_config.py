from pathlib import Path

import pytest

from app.config import Provider, Settings


def test_defaults() -> None:
    settings = Settings()
    assert settings.model_name == "qwen3:14b-16k"
    assert settings.decodo_key is None
    assert settings.google_api_key is None
    assert settings.decodo_monthly_cap == 10_000
    assert settings.google_daily_quota == 10_000


def test_env_variables_use_the_prefix(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("YOUTUBE_READER_MODEL_NAME", "other")
    monkeypatch.setenv("YOUTUBE_READER_DECODO_MONTHLY_CAP", "5")
    settings = Settings()
    assert settings.model_name == "other"
    assert settings.decodo_monthly_cap == 5


def test_env_file_is_read_from_the_working_directory(tmp_path: Path) -> None:
    (tmp_path / ".env").write_text("YOUTUBE_READER_DECODO_KEY=secret-value\n")
    key = Settings().decodo_key
    assert key is not None
    assert key.get_secret_value() == "secret-value"


def test_keys_are_not_in_repr_or_str() -> None:
    settings = Settings(decodo_key="secret-value", google_api_key="other-secret")  # type: ignore[arg-type]
    text = repr(settings) + str(settings)
    assert "secret-value" not in text
    assert "other-secret" not in text


def test_paths_live_under_the_data_dir(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path)
    assert settings.cache_dir == tmp_path / "cache"
    assert settings.usage_path(Provider.DECODO) == tmp_path / "usage-decodo.json"
    assert settings.usage_path(Provider.GOOGLE) == tmp_path / "usage-google.json"
