"""What a feature provides, and how an app hosts it."""
from contextlib import AsyncExitStack
from dataclasses import dataclass
from typing import AsyncContextManager, Callable, Iterable, Optional

from fastapi import APIRouter, FastAPI


@dataclass(frozen=True)
class Feature:
    name: str  # Its URL prefix: routes are served under /<name>
    router: APIRouter
    # Optional startup and shutdown work, such as opening storage or a listener.
    # It gets the host app; keep what the routes need in app.state.
    lifespan: Optional[Callable[[FastAPI], AsyncContextManager[None]]] = None
    # Optional whole pages the feature serves itself. They're at /<name> in every deployment, never under /api.
    pages: Optional[APIRouter] = None


def include_features(app: FastAPI, features: Iterable[Feature], prefix: str = "") -> None:
    """Serve each feature's routes."""
    for feature in features:
        app.include_router(feature.router, prefix=f"{prefix}/{feature.name}", tags=[feature.name])
        if feature.pages:
            app.include_router(feature.pages, prefix=f"/{feature.name}")


async def start_features(app: FastAPI, features: Iterable[Feature], stack: AsyncExitStack) -> None:
    """Run each feature's startup work. The stack undoes it on shutdown."""
    for feature in features:
        if feature.lifespan:
            await stack.enter_async_context(feature.lifespan(app))
