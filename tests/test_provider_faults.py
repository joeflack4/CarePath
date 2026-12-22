"""
The whole chat against a small fake provider on this machine that can be busy, slow, gone or down.

The app, its client and the connection are real. No outside network and no cost.
"""
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from carepath_common import providers
from service_chat.config import settings

ANSWER = "Answer from the fake provider."
PRIMARY, FALLBACK = "one", "two"


class Fake(BaseHTTPRequestHandler):
    """What each provider does is in `server.does`: a list for its next requests, the last one over and over."""

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        name = body["model"].partition(":")[2]
        self.server.asked.append(name)
        does = self.server.does[name]
        what = does.pop(0) if len(does) > 1 else does[0]
        if what == "down":  # Hangs up without an answer
            self.close_connection = True
            return
        if what == "slow":
            self.server.release.wait(5)
            self.close_connection = True
            return
        status, answer = {
            "ok": (200, {"choices": [{"message": {"content": ANSWER}, "finish_reason": "stop"}]}),
            "busy": (429, {"error": {"message": "engine_overloaded"}}),
            "broken": (500, {}),
            "gone": (400, {"error": {"code": "model_not_supported"}}),
        }[what]
        data = json.dumps(answer).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass


@pytest.fixture
def fake(monkeypatch):
    server = ThreadingHTTPServer(("127.0.0.1", 0), Fake)
    server.does, server.asked, server.release = {}, [], threading.Event()
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setattr(providers, "URL", f"http://127.0.0.1:{server.server_port}/v1/chat/completions")
    for name, value in {"DEFAULT_LLM_MODE": "hosted", "HF_API_TOKEN": "fake", "HF_CHAT_MODEL": f"some/model:{PRIMARY}",
                        "HF_FALLBACK_PROVIDERS": FALLBACK, "HF_ATTEMPT_SECONDS": 0.3, "HF_TIMEOUT_SECONDS": 3}.items():
        monkeypatch.setattr(settings, name, value)
    providers._failed_at.clear()
    yield server
    server.release.set()
    server.shutdown()
    server.server_close()
    providers._failed_at.clear()


def ask(client):
    return client.post("/api/triage", json={"patient_mrn": "P000123", "query": "What are my medications?"})


@pytest.mark.parametrize("trouble", ["busy", "broken", "gone", "slow", "down"])
def test_the_chat_still_answers_when_its_first_provider_is_in_trouble(combined_client, fake, trouble):
    fake.does = {PRIMARY: [trouble], FALLBACK: ["ok"]}
    response = ask(combined_client)
    assert response.status_code == 200, response.text
    assert response.json()["response"] == ANSWER and fake.asked[-1] == FALLBACK


def test_one_busy_answer_is_no_trouble_at_all(combined_client, fake):
    fake.does = {PRIMARY: ["busy", "ok"], FALLBACK: ["gone"]}
    assert ask(combined_client).status_code == 200
    assert fake.asked == [PRIMARY] * 3  # The answer, the check of the question beside it, and one of them again


@pytest.mark.parametrize("trouble", ["busy", "broken", "gone", "slow", "down"])
def test_the_chat_says_so_in_time_when_every_provider_is_in_trouble(combined_client, fake, trouble):
    fake.does = {PRIMARY: [trouble], FALLBACK: [trouble]}
    start = time.monotonic()
    response = ask(combined_client)
    assert response.status_code == 503, response.text
    assert "try again" in response.json()["detail"]["error"]
    assert time.monotonic() - start < settings.HF_TIMEOUT_SECONDS + 1
    assert set(fake.asked) == {PRIMARY, FALLBACK}
