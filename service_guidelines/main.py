"""What the image runs: uvicorn service_guidelines.main:app"""
import logging

from carepath_common.web import configure_logging
from service_guidelines.app import create_app

configure_logging("INFO")
# A search's address holds what was typed, so requests aren't logged one by one. The MCP library's messages could quote arguments
logging.getLogger("uvicorn.access").disabled = True
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("mcp").setLevel(logging.WARNING)

app = create_app()
