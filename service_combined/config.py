"""Configuration for service_combined. The chat and DB API settings apply too."""
from pathlib import Path

from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    """Application settings loaded from environment variables."""

    FRONTEND_DIST: str = str(Path(__file__).resolve().parent.parent / "frontend_chat" / "dist")
    # "staging" or "uat" for a copy that asks for GATE_PASSWORD before it serves anything. Empty for the live site
    ENVIRONMENT: str = ""
    GATE_PASSWORD: str = ""

    class Config:
        env_file = ".env"
        case_sensitive = True
        extra = "ignore"  # Ignore extra env vars from shared .env file


# Global settings instance
settings = Settings()
