# Chitransh -CraonAI- Assignment
from functools import lru_cache
from pathlib import Path

from pydantic import SecretStr, field_validator
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    gemini_api_key: SecretStr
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

    @field_validator("gemini_api_key")
    @classmethod
    def key_is_set(cls, value: SecretStr) -> SecretStr:
        if not value.get_secret_value().strip():
            raise ValueError("GEMINI_API_KEY is empty. Add your key to the .env file.")
        return value


@lru_cache
def get_settings() -> Settings:
    return Settings()
