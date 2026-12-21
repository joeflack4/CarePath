"""Web setup shared by every CarePath app."""
import logging

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

LOG_FORMAT = "%(asctime)s - %(name)s - %(levelname)s - %(message)s"


def configure_logging(level: str) -> None:
    """Use one timestamped format for the app and for uvicorn's access log."""
    logging.basicConfig(level=getattr(logging, level), format=LOG_FORMAT, force=True)
    access_logger = logging.getLogger("uvicorn.access")
    access_logger.setLevel(logging.INFO)
    access_logger.handlers.clear()
    handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter(LOG_FORMAT))
    access_logger.addHandler(handler)
    access_logger.propagate = False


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
