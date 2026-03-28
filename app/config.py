from pydantic_settings import BaseSettings
from functools import lru_cache


class Settings(BaseSettings):
    # LINE
    line_channel_secret: str
    line_channel_access_token: str

    # Gemini
    gemini_api_key: str

    # Database
    database_url: str = "postgresql+asyncpg://bankbot:bankbot@db:5432/bankbot"

    # RAG settings
    rag_top_k: int = 5
    embedding_dimension: int = 3072  # gemini-embedding-001

    # Optional: override ngrok URL (auto-detected if not set)
    base_url: str = ""

    model_config = {"env_file": ".env", "extra": "ignore"}


@lru_cache
def get_settings() -> Settings:
    return Settings()
