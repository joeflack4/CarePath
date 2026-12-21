"""Configuration for the apps feature."""
from pathlib import Path
from typing import Optional

from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    """Application settings loaded from environment variables."""

    APPS_ENABLED: bool = True
    APPS_SERVER: str = str(Path(__file__).resolve().parents[2] / "apps" / "server.mjs")
    # Where the Node service is, when it isn't started from here (AWS)
    APPS_URL: str = ""

    # This service's public address, for sign-in redirects. The Cloud Run deploy sets it.
    # Without it, http://localhost:PORT is used and other addresses can't launch the growth chart.
    APP_URL: str = ""
    # Where "Back to CarePath" goes, when the frontend has another address (AWS)
    CAREPATH_URL: str = ""
    PORT: Optional[int] = None

    # Internal ports, only on 127.0.0.1. By default PORT + 1 and PORT + 2, or any free port if PORT isn't set.
    MLLP_PORT: Optional[int] = None
    APPS_PORT: Optional[int] = None

    NODE_HEAP_MB: int = 64

    class Config:
        env_file = ".env"
        case_sensitive = True
        extra = "ignore"  # Ignore extra env vars from shared .env file

    def internal_port(self, value: Optional[int], offset: int) -> int:
        if value is not None:
            return value
        return self.PORT + offset if self.PORT else 0


# Global settings instance
settings = Settings()
