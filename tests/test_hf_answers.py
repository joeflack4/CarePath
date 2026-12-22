"""An answer from the Hugging Face model ends cleanly, also when it reaches the length limit."""
import asyncio

import httpx
import pytest

from service_chat.config import Settings
from service_chat.services import hf_client
from service_chat.services.hf_client import SHORTENED_NOTE, shorten_to_last_sentence
from service_chat.services.rag_service import build_prompt


def ask(monkeypatch, content, finish_reason):
    sent = {}

    async def post(self, url, headers=None, json=None):
        sent.update(json)
        choice = {"message": {"content": content}, "finish_reason": finish_reason}
        return httpx.Response(200, json={"choices": [choice]}, request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx.AsyncClient, "post", post)
    return asyncio.run(hf_client.generate_response_hosted("Hi", {})), sent


def test_the_limit_stays_small():
    assert 256 < Settings.model_fields["HF_MAX_NEW_TOKENS"].default <= 600


def test_the_prompt_asks_for_a_short_complete_answer():
    assert "complete sentences" in build_prompt("Hi", {})


def test_a_finished_answer_is_left_alone(monkeypatch):
    answer, sent = ask(monkeypatch, "All good. Ask your care team", "stop")
    assert answer == "All good. Ask your care team"
    assert sent["max_tokens"] == hf_client.settings.HF_MAX_NEW_TOKENS


def test_hidden_thinking_is_off_unless_the_model_needs_it(monkeypatch):
    monkeypatch.setattr(hf_client.settings, "HF_REASONING_EFFORT", "none")
    assert ask(monkeypatch, "Fine.", "stop")[1]["reasoning_effort"] == "none"
    monkeypatch.setattr(hf_client.settings, "HF_REASONING_EFFORT", "")
    assert "reasoning_effort" not in ask(monkeypatch, "Fine.", "stop")[1]


def test_an_answer_at_the_limit_is_trimmed(monkeypatch):
    answer, _ = ask(monkeypatch, "Potassium is 4.1 mmol/L. It’s always best to talk with your care", "length")
    assert answer == f"Potassium is 4.1 mmol/L.\n\n{SHORTENED_NOTE}"


@pytest.mark.parametrize("cut, kept", [
    ("Here:\n\n1. **Kidneys** are fine.\n2. **Blood", "Here:\n\n1. **Kidneys** are fine."),
    ("Your results:\n- Glucose: normal\n- Platelets: nor", "Your results:\n- Glucose: normal"),
    ("Fine. Some things, e.g. the whi", "Fine."),
    ("It is **high. Ask", "It is **high.**"),
    ("Your white blood cell cou", "Your white blood cell…"),
    ("Done.", "Done."),
])
def test_where_a_cut_answer_ends(cut, kept):
    assert shorten_to_last_sentence(cut) == f"{kept}\n\n{SHORTENED_NOTE}"
