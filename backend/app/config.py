# Chitransh -CraonAI- Assignment
from functools import lru_cache
from pathlib import Path

from pydantic import SecretStr
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    gemini_api_key: SecretStr = SecretStr("")
    key_file: Path = Path("/run/key/gemini")
    gemini_model: str = "gemini-3.5-flash-lite"
    gemini_fallback_model: str = "gemini-3.1-flash-lite"
    embedding_model: str = "gemini-embedding-2"
    embedding_dimensions: int = 768

    mongodb_url: str = "mongodb://localhost:27017/?directConnection=true"
    mongodb_database: str = "media_assistant"
    redis_url: str = "redis://localhost:6379/0"

    data_dir: Path = Path("/data")
    max_file_mb: int = 500
    max_duration_minutes: int = 120


@lru_cache
def get_settings() -> Settings:
    return Settings()
