"""The addresses visitors use to reach this app, which sign-in redirects need."""
import re
from typing import Optional
from urllib.parse import urlsplit

from fastapi import Request
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    # The API's public address, without a path. The Cloud Run deployment sets it. Not needed on localhost.
    APP_URL: str = ""

    class Config:
        env_file = ".env"
        case_sensitive = True
        extra = "ignore"


settings = Settings()

LOOPBACK = ("localhost", "127.0.0.1", "::1")


def public_origin(request: Request) -> Optional[str]:
    """
    This app's own address, or None if it isn't known.

    The Host header is only believed on localhost. Elsewhere a caller could use it to misdirect a sign-in.
    """
    if settings.APP_URL:
        parts = urlsplit(settings.APP_URL)
        return f"{parts.scheme}://{parts.netloc}"
    if request.url.hostname in LOOPBACK:
        return f"{request.url.scheme}://{request.url.netloc}"
    return None


def feature_url(request: Request, feature: str) -> Optional[str]:
    """The public address of the "fhir" or "growth-chart" feature. Only their own routes can ask."""
    origin = public_origin(request)
    prefix = re.split("/(?:fhir|growth-chart)/", request.url.path)[0]  # "/api" on Cloud Run, "" on AWS
    return f"{origin}{prefix}/{feature}" if origin else None
