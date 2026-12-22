"""
The chat, as an experiment asks it: the same record, prompt, model and settings as for a visitor's question.

This is the only place where experiments touch the chat's code. It skips what belongs to a visitor: the limit for each
visitor and day, and the chat history. When the chat gets one function that answers a question (docs/design-experiments.md,
"What the chat should offer"), `ask` becomes a call to it.
"""
import logging
import time
from typing import Any, Dict, NamedTuple, Optional, Protocol

from features.experiments.base import fingerprint

logger = logging.getLogger(__name__)

# Dollars for a token, and characters in a token. The chat doesn't say yet what an answer cost, so this is an estimate that is
# rather too high: the three providers it may use charge 0.075 and 0.30 dollars for a million tokens, and less for repeated text
PRICE_IN, PRICE_OUT, CHARACTERS = 0.1e-6, 0.4e-6, 3


class Answer(NamedTuple):
    text: str
    record: Dict[str, Any]  # The patient's summary, as the chat got it for this question
    shown: str  # The same as the model saw it, with the rules around it
    seconds: float
    cost_usd: float
    cost_estimated: bool
    provider: Optional[str] = None  # None: the chat doesn't say
    refused: Optional[bool] = None  # The same. False only if the chat says that it didn't refuse
    reason: Optional[str] = None  # Why it refused


class ChatFailed(Exception):
    """No answer came. The message is fit to show."""

    def __init__(self, message: str, cost_usd: float = 0.0):
        super().__init__(message)
        self.cost_usd = cost_usd  # At most. A call that failed may have been charged


class Chat(Protocol):
    costs_money: bool
    typical_usd: float  # For one question, before there is a run to learn from

    def versions(self) -> Dict[str, Any]: ...

    async def ask(self, patient: str, text: str) -> Answer: ...


class LiveChat:
    typical_usd = 0.0003

    def __init__(self, data_api):
        from service_chat.config import settings

        self._settings, self._data_api = settings, data_api
        self.costs_money = settings.DEFAULT_LLM_MODE == "hosted"

    def versions(self) -> Dict[str, Any]:
        from service_chat.services import rag_service

        settings, hosted = self._settings, self.costs_money
        return {
            "prompt": getattr(rag_service, "PROMPT_VERSION", None),  # None: it has no number yet
            "prompt_fingerprint": fingerprint(rag_service.build_prompt("", {})),
            "model": settings.HF_CHAT_MODEL if hosted else settings.DEFAULT_LLM_MODE,
            "model_settings": {
                "temperature": settings.HF_TEMPERATURE, "max_tokens": settings.HF_MAX_NEW_TOKENS,
                "reasoning_effort": settings.HF_REASONING_EFFORT,
                "fallback_providers": getattr(settings, "HF_FALLBACK_PROVIDERS", ""),
            } if hosted else {},
        }

    def _cost(self, prompt: str, answer_tokens: float) -> float:
        return len(prompt) / CHARACTERS * PRICE_IN + answer_tokens * PRICE_OUT if self.costs_money else 0.0

    async def ask(self, patient: str, text: str) -> Answer:
        from service_chat.services import llm_client, rag_service

        try:
            record = await self._data_api.get_patient_summary(patient)
        except Exception as error:
            logger.error("An experiment couldn't read a record: %s", type(error).__name__)
            raise ChatFailed("The patient's record could not be read") from error
        prompt = rag_service.build_prompt(text, record)
        started = time.perf_counter()
        try:
            answer = await llm_client.generate_response(self._settings.DEFAULT_LLM_MODE, text, record)
        except Exception as error:  # The chat's own code has logged the details, which aren't for the page
            logger.error("An experiment got no answer: %s", type(error).__name__)
            raise ChatFailed("The model did not answer", self._cost(prompt, self._settings.HF_MAX_NEW_TOKENS)) from error
        return Answer(answer.replace("\x00", ""), record, rag_service.build_prompt("", record), round(time.perf_counter() - started, 2),
                      self._cost(prompt, len(answer) / CHARACTERS), self.costs_money)


def open_chat(app) -> Optional[Chat]:
    """The chat in this process, or None on AWS, where it's a service of its own."""
    data_api = getattr(app.state, "data_api", None)
    return LiveChat(data_api) if data_api else None
