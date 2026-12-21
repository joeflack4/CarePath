"""Test setup. No accounts, network or models are needed.

Tests marked with the `target` fixture run against both deployment shapes:
  aws       separate chat and DB apps, talking real HTTP
  cloudrun  service_combined
"""
import os
import threading
import time

# Settings are read on import, so set them first. These also override any local .env file.
os.environ.update(
    DATA_STORE="memory",
    DEFAULT_LLM_MODE="mock",
    ALLOWED_LLM_MODES="",
    TRIAGE_MAX_PER_MINUTE="0",
    TRIAGE_MAX_PER_DAY="0",
    TRUST_X_FORWARDED_FOR="false",
    HF_API_TOKEN="",
    APP_URL="",
    SERVICE_TOKEN="test-only-service-token-0123456789",
    LOGIN_MAX_PER_MINUTE="0",
    MLLP_PORT="0",
    SAMPLE_PAUSE_SECONDS="0",
)

import pytest  # noqa: E402
import uvicorn  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from service_chat.app import create_app as create_chat_app  # noqa: E402
from service_chat.config import settings as chat_settings  # noqa: E402
from service_combined.app import create_app as create_combined_app  # noqa: E402
from service_combined.config import settings as combined_settings  # noqa: E402
from service_db_api.app import create_app as create_db_app  # noqa: E402


class Target:
    """One deployment shape, addressed the way the frontend addresses it."""

    def __init__(self, name, chat, db, prefix=""):
        self.name = name
        self._chat = chat
        self._db = db
        self.prefix = prefix
        self.browser = db  # For the features' own tests, which need cookies and redirects

    def ask(self, **body):
        body = {"patient_mrn": "P000123", "query": "What are my medications?", **body}
        return self._chat.post(f"{self.prefix}/triage", json=body)

    def chat(self, path):
        return self._chat.get(self.prefix + path)

    def db(self, path):
        return self._db.get(self.prefix + path)

    def send(self, path, **options):
        return self._db.post(self.prefix + path, **options)


@pytest.fixture
def db_client():
    with TestClient(create_db_app()) as client:
        yield client


@pytest.fixture
def combined_client(tmp_path, monkeypatch):
    (tmp_path / "index.html").write_text("<title>CarePath</title>")
    monkeypatch.setattr(combined_settings, "FRONTEND_DIST", str(tmp_path))
    with TestClient(create_combined_app(), base_url="http://localhost") as client:
        yield client


@pytest.fixture
def db_server():
    """The DB API on a real port."""
    server = uvicorn.Server(uvicorn.Config(create_db_app(), host="127.0.0.1", port=0, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.time() + 10
    while not server.started:
        assert time.time() < deadline, "DB API didn't start"
        time.sleep(0.02)
    port = server.servers[0].sockets[0].getsockname()[1]
    yield f"http://127.0.0.1:{port}"
    server.should_exit = True
    thread.join(timeout=10)


@pytest.fixture(params=["aws", "cloudrun"])
def target(request, monkeypatch):
    if request.param == "cloudrun":
        client = request.getfixturevalue("combined_client")
        yield Target("cloudrun", client, client, "/api")
        return

    import httpx

    url = request.getfixturevalue("db_server")
    monkeypatch.setattr(chat_settings, "DB_API_BASE_URL", url)
    with TestClient(create_chat_app()) as chat, httpx.Client(base_url=url) as db:
        yield Target("aws", chat, db)
