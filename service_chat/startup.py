"""Startup work for the chat API."""
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI

from service_chat.config import settings
from carepath_common.limits import RateLimiter
from service_chat.services.data_api import DataApiClient

logger = logging.getLogger(__name__)


def load_default_model() -> None:
    """Load the default model now, so the first request doesn't wait for it."""
    mode = settings.DEFAULT_LLM_MODE
    if mode == "gguf":
        from service_chat.services.llm_client import _load_gguf_model_cached
        _load_gguf_model_cached()
    elif mode in ("qwen", "Qwen3-4B-Thinking-2507"):
        from service_chat.services.llm_client import _load_model_cached
        _load_model_cached()
    elif mode == "hosted":
        from service_chat.services.hf_client import warmup_hf_model
        warmup_hf_model()


def set_up_chat(app: FastAPI, data_api: DataApiClient) -> None:
    """Give an app the state the chat routers need."""
    app.state.data_api = data_api
    app.state.rate_limiter = RateLimiter()
    app.state.model_ready = False


@asynccontextmanager
async def chat_lifespan(app: FastAPI):
    """
    Load the model before the app is marked ready.

    This keeps Kubernetes from routing traffic to pods that would block during model loading.
    """
    logger.info("Loading model (DEFAULT_LLM_MODE=%s)", settings.DEFAULT_LLM_MODE)
    try:
        load_default_model()
    except Exception as e:
        logger.error("Failed to load model during startup: %s", e)
        raise
    searching = settings.ENABLE_VECTOR_CONTEXT
    if searching:  # Imported only then, so that nothing of it costs anything while it's off
        from service_chat.services import vector_context
        await vector_context.start()
    if settings.ENABLE_CHAT_TOOLS:  # Imported now, so that the first question doesn't wait for it
        from service_chat.services.answer import chat_tools
        chat_tools()
    app.state.model_ready = True
    logger.info("Ready to serve requests")
    try:
        yield
    finally:
        if searching:
            await vector_context.close()
