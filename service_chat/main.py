"""Entry point for running the Chat API as its own service (local development and AWS EKS)."""
from carepath_common.web import configure_logging
from service_chat.app import create_app
from service_chat.config import settings

configure_logging(settings.LOG_LEVEL)
app = create_app()
