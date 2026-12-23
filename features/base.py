"""What a feature provides, and how an app hosts it."""
from contextlib import AsyncExitStack
from dataclasses import dataclass
from typing import AsyncContextManager, Callable, Iterable, Optional

from fastapi import APIRouter, Depends, FastAPI

from carepath_common.access import require_user


@dataclass(frozen=True)
class Feature:
    name: str  # Its URL prefix: routes are served under /<name>
    router: APIRouter
    # Optional startup and shutdown work, such as opening storage or a listener.
    # It gets the host app; keep what the routes need in app.state.
    lifespan: Optional[Callable[[FastAPI], AsyncContextManager[None]]] = None
    # Every route needs a signed-in user, unless the feature says it takes care of that for each route itself.
    # tests/test_access.py fails for any route that's left open and isn't on its short public list.
    checks_access_itself: bool = False
    # Routes for another service of ours, served at the root on every deployment. Each checks by itself who calls
    outside: Optional[APIRouter] = None


def include_features(app: FastAPI, features: Iterable[Feature], prefix: str = "") -> None:
    """Serve each feature's routes."""
    for feature in features:
        access = [] if feature.checks_access_itself else [Depends(require_user)]
        app.include_router(feature.router, prefix=f"{prefix}/{feature.name}", tags=[feature.name], dependencies=access)
        if feature.outside:
            app.include_router(feature.outside)


async def start_features(app: FastAPI, features: Iterable[Feature], stack: AsyncExitStack) -> None:
    """Run each feature's startup work. The stack undoes it on shutdown."""
    for feature in features:
        if feature.lifespan:
            await stack.enter_async_context(feature.lifespan(app))
