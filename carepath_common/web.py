"""Web setup shared by every CarePath app."""
import logging

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware

from carepath_common.log_privacy import PrivateFormatter

LOG_FORMAT = "%(asctime)s - %(name)s - %(levelname)s - %(message)s"


def configure_logging(level: str) -> None:
    """Use one timestamped format for the app and for uvicorn's access log, without what identifies a patient."""
    logging.basicConfig(level=getattr(logging, level), force=True)
    for root_handler in logging.getLogger().handlers:
        root_handler.setFormatter(PrivateFormatter(LOG_FORMAT))
    access_logger = logging.getLogger("uvicorn.access")
    access_logger.setLevel(logging.INFO)
    access_logger.handlers.clear()
    handler = logging.StreamHandler()
    handler.setFormatter(PrivateFormatter(LOG_FORMAT))
    access_logger.addHandler(handler)
    access_logger.propagate = False


def add_no_store(app: FastAPI, prefix: str = "") -> None:
    """Keep browsers and proxies from storing API answers: most are about a patient."""

    @app.middleware("http")
    async def no_store(request: Request, call_next):
        response = await call_next(request)
        if request.url.path.startswith(prefix):
            response.headers["Cache-Control"] = "no-store"
        return response


def add_cors(app: FastAPI, origins: str) -> None:
    """Allow the given comma-separated origins ("*" for any, empty for none)."""
    allowed = [origin.strip() for origin in origins.split(",") if origin.strip()]
    if allowed:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=allowed,
            allow_methods=["*"],
            allow_headers=["*"],
        )
