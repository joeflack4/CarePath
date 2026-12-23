"""Configuration for service_combined. The chat and DB API settings apply too."""
from pathlib import Path

from carepath_common.settings import AppSettings


class Settings(AppSettings):
    """Application settings loaded from environment variables."""

    FRONTEND_DIST: str = str(Path(__file__).resolve().parent.parent / "frontend_chat" / "dist")
    # "staging" or "uat" for a copy that asks for GATE_PASSWORD before it serves anything. Empty for the live site
    ENVIRONMENT: str = ""
    GATE_PASSWORD: str = ""


# Global settings instance
settings = Settings()
