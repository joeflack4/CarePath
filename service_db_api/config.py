"""Configuration for service_db_api using pydantic-settings."""
from pathlib import Path
from typing import Literal

from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    """Application settings loaded from environment variables."""

    # Where data lives: "mongo", or "memory" (synthetic data, lost on restart)
    DATA_STORE: Literal["mongo", "memory"] = "mongo"
    SYNTHETIC_DATA_DIR: str = str(Path(__file__).resolve().parent.parent / "data" / "synthetic")
    MEMORY_MAX_CHAT_LOGS: int = 200  # Oldest are dropped first

    # MongoDB settings
    MONGODB_URI: str = "mongodb://localhost:27017"
    MONGODB_DB_NAME: str = "carepath"
    MONGODB_SEED_IF_EMPTY: bool = False  # Load the synthetic data when there are no patients
    MONGODB_REFRESH_DAYS: int = 0  # At a start, load it again if it's older than this, so that "last week" stays true. 0: never
    MONGODB_CHAT_LOG_DAYS: int = 0  # Chats that visitors had are deleted after this. 0: never
    FALL_BACK_TO_MEMORY: bool = False  # Start with memory if the database can't be reached. Only for a single copy of the app

    # What the chat service sends to show who it is. Required, and the same for both. Not used by service_combined
    SERVICE_TOKEN: str = ""

    # Set to true if the page is at another address than this API, where the session cookie doesn't reach. Signing in then
    # also returns the session id, for the page to send in a header. Never used by service_combined
    PAGE_IS_ELSEWHERE: bool = False

    # API settings
    API_PORT_DB_API: int = 8001
    CORS_ORIGINS: str = "*"  # Comma-separated
    LOG_LEVEL: str = "INFO"

    class Config:
        env_file = ".env"
        case_sensitive = True
        extra = "ignore"  # Ignore extra env vars from shared .env file


# Global settings instance
settings = Settings()
