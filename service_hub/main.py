"""What the images run: uvicorn service_hub.main:app"""
from typing import Any


def __getattr__(name: str) -> Any:
    from service_hub import api

    return getattr(api, name)
