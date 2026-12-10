from enum import StrEnum
from pathlib import Path

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Provider(StrEnum):
    """Where the video is read from: Decodo's YouTube templates or YouTube's official API."""

    DECODO = "decodo"
    GOOGLE = "google"


class Settings(BaseSettings):
    """Application settings; every field can be overridden with a YOUTUBE_READER_* variable."""

    # Values also come from a .env file in the working directory (git ignores it; see .env.example).
    model_config = SettingsConfigDict(
        env_prefix="YOUTUBE_READER_", env_file=".env", env_file_encoding="utf-8", extra="ignore"
    )

    model_name: str = "qwen3:14b-16k"
    ollama_base_url: str = "http://localhost:11434/v1"
    data_dir: Path = Field(default_factory=lambda: Path.home() / ".youtube-reader")
    # Keys are SecretStr: never printed or logged.
    decodo_key: SecretStr | None = None
    # Free plan: 10 000 requests a month; the provider stops before going over this local count.
    decodo_monthly_cap: int = Field(default=10_000, ge=0)
    google_api_key: SecretStr | None = None
    # YouTube gives each project 10 000 quota units a day by default.
    google_daily_quota: int = Field(default=10_000, ge=0)
    # Top comments the Google provider asks for (one quota unit, up to 100).
    google_max_comments: int = Field(default=50, ge=1, le=100)
    # A folder in the Obsidian vault where summaries are exported as notes; without it the page
    # only offers to download the note.
    obsidian_dir: Path | None = None

    @property
    def cache_dir(self) -> Path:
        return self.data_dir / "cache"

    @property
    def history_path(self) -> Path:
        return self.data_dir / "history.db"

    def usage_path(self, provider: Provider) -> Path:
        return self.data_dir / f"usage-{provider.value}.json"


def get_settings() -> Settings:
    return Settings()
