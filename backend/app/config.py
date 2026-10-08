"""Application settings, loaded from environment variables (prefix ``F1PERF_``) or ``.env``."""

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="F1PERF_", env_file=".env", extra="ignore")

    app_name: str = "F1 Performance Analysis API"
    version: str = "0.1.0"
    database_url: str = "postgresql+psycopg://f1perf:f1perf@127.0.0.1:5432/f1perf"
    openf1_base_url: str = "https://api.openf1.org/v1"
    data_dir: Path = Path("data")


@lru_cache
def get_settings() -> Settings:
    return Settings()
