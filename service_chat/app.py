"""Builds the CarePath Chat API."""
from fastapi import FastAPI

from carepath_common.access import checked_service_token
from carepath_common.web import add_cors, add_no_store
from service_chat.config import settings
from service_chat.routers import health, triage
from service_chat.services.data_api import DataApiClient
from service_chat.startup import chat_lifespan, set_up_chat


def create_app() -> FastAPI:
    """Create the Chat API, which reaches the DB API at DB_API_BASE_URL. Won't start without a service token."""
    data_api = DataApiClient(settings.DB_API_BASE_URL, checked_service_token(settings.SERVICE_TOKEN))
    app = FastAPI(
        title="CarePath Chat API",
        version="0.1.0",
        description="AI-powered chat service for patient assistance with RAG and tracing",
        lifespan=chat_lifespan
    )
    set_up_chat(app, data_api)
    app.state.find_user = data_api.find_user
    app.state.service_token = None  # This service only sends one
    add_no_store(app)
    add_cors(app, settings.CORS_ORIGINS)
    app.include_router(health.router, tags=["health"])
    app.include_router(triage.router, tags=["triage"])

    @app.get("/")
    async def root():
        """Root endpoint."""
        return {
            "service": "CarePath Chat API",
            "version": "0.1.0",
            "description": "AI-powered chat service for patient assistance",
            "default_llm_mode": settings.DEFAULT_LLM_MODE,
            "vector_mode": settings.VECTOR_MODE
        }

    return app
