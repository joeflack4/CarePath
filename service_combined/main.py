"""Entry point for running everything as one service (GCP Cloud Run)."""
from carepath_common.web import configure_logging
from service_chat.config import settings
from service_combined.app import create_app

configure_logging(settings.LOG_LEVEL)
app = create_app()
