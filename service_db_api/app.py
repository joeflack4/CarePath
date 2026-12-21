"""Builds the CarePath DB API."""
import logging
from contextlib import AsyncExitStack, asynccontextmanager
from typing import Optional

from fastapi import Depends, FastAPI

from carepath_common.access import checked_service_token, require_service, require_user
from carepath_common.web import add_cors, add_no_store
from features import FEATURES
from features.auth.sessions import Sessions
from features.base import include_features, start_features
from service_db_api.config import settings
from service_db_api.db.base import DataStore
from service_db_api.db.factory import create_store
from service_db_api.routers import chat_logs, claims, documents, encounters, health, patients

logger = logging.getLogger(__name__)

# Read-only routes. Each needs a signed-in user, and checks which patient they may see
READ_ROUTERS = (
    (patients.router, "patients"),
    (encounters.router, "encounters"),
    (claims.router, "claims"),
    (documents.router, "documents"),
    (chat_logs.read_router, "chat-logs"),
)


@asynccontextmanager
async def store_lifespan(store: DataStore):
    """Keep the store connected while an app runs."""
    await store.connect()
    ping = await store.ping()
    if ping["success"]:
        logger.info("Connected to data store %s (latency: %sms)", store.name, ping["latency_ms"])
    else:
        logger.error("Data store %s is not answering: %s", store.name, ping.get("error"))
    try:
        yield
    finally:
        await store.close()


def set_up_access(app: FastAPI, store: DataStore, service_token: Optional[str], page_is_elsewhere: bool) -> None:
    """Give an app the state that carepath_common.access and features/auth need."""
    app.state.sessions = Sessions(store)
    app.state.find_user = app.state.sessions.user
    app.state.service_token = service_token
    app.state.page_is_elsewhere = page_is_elsewhere


def create_app(store: Optional[DataStore] = None, service_token: Optional[str] = None) -> FastAPI:
    """
    Create the DB API.

    Pass a store only if the caller connects and closes it. The caller then hosts the features too.
    Won't start without a service token, because chat logs and patients would be open to anyone who sends none.
    """
    service_token = checked_service_token(service_token or settings.SERVICE_TOKEN)
    owns_store = store is None
    store = store or create_store(settings)
    features = FEATURES if owns_store else ()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if owns_store:
            async with store_lifespan(store), AsyncExitStack() as stack:
                await start_features(app, features, stack)
                yield
        else:
            yield

    app = FastAPI(
        title="CarePath DB API",
        version="0.1.0",
        description="Data service for CarePath AI",
        lifespan=lifespan,
    )
    app.state.store = store
    set_up_access(app, store, service_token, page_is_elsewhere=settings.PAGE_IS_ELSEWHERE)
    add_no_store(app)
    add_cors(app, settings.CORS_ORIGINS)

    app.include_router(health.router, tags=["health"])
    for router, tag in READ_ROUTERS:
        app.include_router(router, tags=[tag], dependencies=[Depends(require_user)])
    app.include_router(chat_logs.write_router, tags=["chat-logs"], dependencies=[Depends(require_service)])
    include_features(app, features)

    @app.get("/")
    async def root():
        """Root endpoint."""
        return {
            "service": "CarePath DB API",
            "version": "0.1.0",
            "description": "Data service for healthcare data",
            "data_store": store.name,
        }

    return app
