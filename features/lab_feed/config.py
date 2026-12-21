"""Settings for the lab feed."""
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    """Application settings loaded from environment variables."""

    MLLP_PORT: int = 2575  # Where HL7 messages arrive, on this machine only. 0 picks a free port.

    class Config:
        env_file = ".env"
        case_sensitive = True
        extra = "ignore"  # Ignore extra env vars from shared .env file


# Global settings instance
settings = Settings()
