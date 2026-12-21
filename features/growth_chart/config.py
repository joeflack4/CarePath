"""Settings for the growth chart, and the addresses it has on this deployment."""
from fastapi import Request
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    """Application settings loaded from environment variables."""

    APP_URL: str = ""  # This service's public address. Empty uses the address of each request.

    class Config:
        env_file = ".env"
        case_sensitive = True
        extra = "ignore"  # Ignore extra env vars from shared .env file


# Global settings instance
settings = Settings()


def own_url(request: Request, route_name: str) -> str:
    """The full address of one of the feature's routes, as a browser sees it."""
    address = settings.APP_URL or str(request.base_url)
    return address.rstrip("/") + request.app.url_path_for(route_name)


def own_ehr(request: Request) -> str:
    """The address of the built-in FHIR server."""
    return own_url(request, "mock_smart_configuration").removesuffix("/.well-known/smart-configuration")
