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
    CHAT_MAX_PER_HOUR="0",
    TRUST_X_FORWARDED_FOR="false",
    HF_API_TOKEN="",
    APP_URL="",
    SERVICE_TOKEN="test-only-service-token-0123456789",
    LOGIN_MAX_PER_MINUTE="0",
    PAGE_IS_ELSEWHERE="true",  # As on AWS. service_combined must ignore it
    MLLP_PORT="0",
    SAMPLE_PAUSE_SECONDS="0",
    AGENT_CASES_PER_MINUTE="0",
    EXPERIMENT_OPEN="false",
    EXPERIMENT_WORKFLOWS="",
    MATCH_CHECK_WORKFLOWS="",
    AGENTS_DATABASE_URL="",
    TYPESAFE_API_KEY="",
    AGENT_SERVICE_URL="",
    AGENT_SERVICE_APP_KEY="",
    AGENT_SERVICE_PASS_KEY="",
    ENABLE_VECTOR_CONTEXT="false",
    VECTOR_DATABASE_URL="",
    ENABLE_CHAT_TOOLS="false",
    GUIDE_SERVICE_URL="",
    GUIDE_APP_KEY="",
)

import pytest  # noqa: E402
import uvicorn  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from service_chat.app import create_app as create_chat_app  # noqa: E402
from service_chat.config import settings as chat_settings  # noqa: E402
from service_combined.app import create_app as create_combined_app  # noqa: E402
from service_combined.config import settings as combined_settings  # noqa: E402
from service_db_api.app import create_app as create_db_app  # noqa: E402


def sign_in(client, mrn=None, prefix=""):
    """Sign a client in as a patient, or as the admin. It keeps the cookie."""
    who = {"role": "patient", "mrn": mrn} if mrn else {"role": "admin"}
    response = client.post(f"{prefix}/auth/login", json=who)
    assert response.status_code == 200, response.text
    return response.json()


class Target:
    """One deployment shape, addressed the way the frontend addresses it. Starts signed in as the admin."""

    def __init__(self, name, chat, db, prefix=""):
        self.name = name
        self._chat = chat
        self._db = db
        self.prefix = prefix
        self.browser = db  # For the features' own tests, which need cookies and redirects
        self.sign_in()

    def sign_in(self, mrn=None):
        """As a patient, or as the admin."""
        answer = sign_in(self._db, mrn, self.prefix)
        if self.name == "aws":  # The chat service is at another address, so it gets the session in a header
            self._chat.headers["Authorization"] = f"Bearer {answer['session']}"

    def sign_out(self):
        assert self.send("/auth/logout").status_code == 204

    def forget(self):
        """Become a visitor who never signed in."""
        for client in (self._db, self._chat):
            client.cookies.clear()
            client.headers.pop("Authorization", None)

    def ask(self, **body):
        body = {"patient_mrn": "P000123", "query": "What are my medications?", **body}
        body = {key: value for key, value in body.items() if value is not None}
        return self._chat.post(f"{self.prefix}/triage", json=body)

    def chat(self, path):
        return self._chat.get(self.prefix + path)

    def db(self, path):
        return self._db.get(self.prefix + path)

    def send(self, path, **options):
        return self._db.post(self.prefix + path, **options)


@pytest.fixture(autouse=True)
def every_field_is_known_to_the_copy_for_uat(monkeypatch):
    """What the agents and experiments keep is copied to UAT field by field. A new field needs a decision first."""
    from scripts.copy_to_uat import COPIED, LEFT_OUT
    from service_db_api.db.memory import MemoryStore

    new, insert, update_one = set(), MemoryStore.insert, MemoryStore.update_one

    def look(collection, record):
        if collection in COPIED:
            new.update(f"{collection}.{field}" for field in set(record) - COPIED[collection])
        elif collection.startswith(("agent_", "experiment_", "chat_limit")) and collection not in LEFT_OUT:
            new.add(collection)

    async def looking_insert(self, collection, record):
        look(collection, record)
        return await insert(self, collection, record)

    async def looking_update(self, collection, filters, changes):
        look(collection, changes)
        return await update_one(self, collection, filters, changes)

    monkeypatch.setattr(MemoryStore, "insert", looking_insert)
    monkeypatch.setattr(MemoryStore, "update_one", looking_update)
    yield
    assert not new, "Decide in scripts/copy_to_uat.py whether UAT gets these. Never copy what a visitor typed"


@pytest.fixture
def db_client():
    """The DB API, signed in as the admin."""
    with TestClient(create_db_app()) as client:
        sign_in(client)
        yield client


@pytest.fixture
def combined_client(tmp_path, monkeypatch):
    (tmp_path / "index.html").write_text("<title>CarePath</title>")
    monkeypatch.setattr(combined_settings, "FRONTEND_DIST", str(tmp_path))
    with TestClient(create_combined_app(), base_url="http://localhost") as client:
        sign_in(client, prefix="/api")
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
    # One visitor, so both services see the same address
    with TestClient(create_chat_app(), client=("127.0.0.1", 50000)) as chat, httpx.Client(base_url=url) as db:
        yield Target("aws", chat, db)
