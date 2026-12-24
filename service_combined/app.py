"""Assembles the frontend, chat API and DB API into one app.

This module only wires things together. Routes and logic belong in service_chat and service_db_api,
so that every deployment gets them.
"""
import secrets
from contextlib import AsyncExitStack, asynccontextmanager
from pathlib import Path

import httpx
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles

from carepath_common import telemetry
from carepath_common.access import require_user
from carepath_common.gate import Gate, checked_password
from carepath_common.web import add_cors, add_no_store
from features import FEATURES, patient_record
from features.base import include_features, start_features
from service_chat.config import settings as chat_settings
from service_chat.routers import triage
from service_chat.services.data_api import DataApiClient
from service_chat.startup import chat_lifespan, set_up_chat
from service_combined.config import settings
from service_db_api.app import READ_ROUTERS, set_up_access, store_lifespan
from service_db_api.app import create_app as create_db_app
from service_db_api.config import settings as db_settings
from service_db_api.db.factory import create_store

SECURITY_HEADERS = {
    "Content-Security-Policy": (
        "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
        "object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'"
    ),
    "Permissions-Policy": "camera=(), geolocation=(), microphone=()",
    "Referrer-Policy": "no-referrer",
    "Strict-Transport-Security": "max-age=31536000",
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
}


LABEL = (
    '<div style="position:fixed;left:12px;bottom:12px;z-index:9999;pointer-events:none;border-radius:6px;padding:4px 10px;'
    'background:#b45309;color:#fff;font:600 13px system-ui,sans-serif">{}</div>'
)


def labelled(page: str, name: str) -> str:
    """The page with the environment's name in a corner, and a note to search engines to stay away."""
    page = page.replace("</head>", '<meta name="robots" content="noindex, nofollow"></head>')
    return page.replace("</body>", LABEL.format("UAT" if name == "uat" else name.title()) + "</body>")


def create_app() -> FastAPI:
    """Create the combined app: the API under /api, the frontend everywhere else."""
    password = checked_password(settings.ENVIRONMENT, settings.GATE_PASSWORD)  # Before anything is set up
    store = create_store(db_settings)
    # The full DB API, writes included. Only the chat API can reach it. They share a token that never leaves this process.
    service_token = secrets.token_urlsafe(32)
    db_app = create_db_app(store, service_token)
    if chat_settings.ENABLE_CHAT_TOOLS:  # They read the whole of a patient's labs and growth. Only for this process's chat
        include_features(db_app, (patient_record.feature,))
    data_api = DataApiClient(
        "http://db-api", service_token, httpx.ASGITransport(app=db_app, raise_app_exceptions=False)
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        telemetry.set_up(f"carepath-{settings.ENVIRONMENT}" if settings.ENVIRONMENT else "carepath")
        try:
            async with store_lifespan(store), chat_lifespan(app), AsyncExitStack() as stack:
                await start_features(app, FEATURES, stack)
                yield
        finally:
            telemetry.shut_down()

    app = FastAPI(
        title="CarePath",
        version="0.1.0",
        lifespan=lifespan,
        docs_url=None,
        redoc_url=None,
        openapi_url="/api/openapi.json"
    )
    app.state.store = store
    set_up_chat(app, data_api)
    # No service token: nothing outside this process may use one here
    set_up_access(app, store, service_token=None, page_is_elsewhere=False)
    add_no_store(app, "/api")
    # The frontend is served from this same address, so no other site needs access by default
    add_cors(app, chat_settings.CORS_ORIGINS if "CORS_ORIGINS" in chat_settings.model_fields_set else "")

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers.update(SECURITY_HEADERS)
        return response

    @app.get("/api/health", tags=["health"])
    async def health():
        return {"status": "ok", "service": "carepath", "version": "0.1.0", "data_store": store.name}

    app.include_router(triage.router, prefix="/api", tags=["triage"])
    for router, tag in READ_ROUTERS:
        app.include_router(router, prefix="/api", tags=[tag], dependencies=[Depends(require_user)])
    include_features(app, FEATURES, prefix="/api")

    @app.api_route("/api/{path:path}", methods=["GET", "POST"], include_in_schema=False)
    async def unknown_api_path(path: str):
        raise HTTPException(status_code=404, detail="Not found")

    if password:
        @app.api_route("/", methods=["GET", "HEAD"], include_in_schema=False)
        @app.api_route("/index.html", methods=["GET", "HEAD"], include_in_schema=False)
        async def labelled_page():
            page = (Path(settings.FRONTEND_DIST) / "index.html").read_text()
            return HTMLResponse(labelled(page, settings.ENVIRONMENT), headers={"Cache-Control": "no-cache"})

    app.mount("/", StaticFiles(directory=settings.FRONTEND_DIST, html=True), name="frontend")
    if password:  # Last, so that it's asked first
        app.add_middleware(Gate, password=password, name=settings.ENVIRONMENT,
                           trust_forwarded=chat_settings.TRUST_X_FORWARDED_FOR)
    app.add_middleware(telemetry.Traced)
    return app
