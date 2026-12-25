"""
The chat, as an experiment asks it: the same record, rules, checks, model and settings as for a visitor's question.

This is the only place where experiments touch the chat's code. It calls the function that visitors' questions go through, and skips
what belongs to a visitor: the limit for each visitor and day, and the chat history.
"""
import logging
import time
from typing import Any, Dict, List, NamedTuple, Optional, Protocol

from features.experiments.base import fingerprint

logger = logging.getLogger(__name__)

# Dollars for a token, and characters in a token. For an estimate when the provider doesn't say what an answer cost, or when none
# came. It's rather too high: the three providers it may use charge 0.075 and 0.30 dollars for a million tokens, and less for repeated text
PRICE_IN, PRICE_OUT, CHARACTERS = 0.1e-6, 0.4e-6, 3


class Answer(NamedTuple):
    text: str
    record: Dict[str, Any]  # The patient's summary, as the chat got it for this question
    shown: str  # The same as the model saw it, with the rules around it
    seconds: float
    cost_usd: float
    cost_estimated: bool
    provider: Optional[str] = None  # None: nobody was asked, or the chat doesn't say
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

    @property
    def extra_reserve_usd(self) -> float:
        """To set aside for a question on top of the usual: with tools, their calls may cost this much."""
        return self._settings.CHAT_TOOL_MAX_COST_USD if self._settings.ENABLE_CHAT_TOOLS and self.costs_money else 0.0

    def versions(self) -> Dict[str, Any]:
        from service_chat.services import rag_service, scope

        settings, hosted = self._settings, self.costs_money
        search = {"vector_context": {"top_k": settings.VECTOR_TOP_K}} if settings.ENABLE_VECTOR_CONTEXT else {}
        tools = {}
        if settings.ENABLE_CHAT_TOOLS and hosted:
            from service_chat.services.answer import chat_tools
            loop = chat_tools()
            if loop:
                tools = {"chat_tools": {"rules": fingerprint([loop.TOOL_RULES]), "steps": settings.CHAT_TOOL_MAX_STEPS,
                                        "calls": settings.CHAT_TOOL_MAX_CALLS, "characters": settings.CHAT_TOOL_RESULT_CHARACTERS}}
        return {
            **search,
            **tools,
            "prompt": rag_service.PROMPT_VERSION,
            # The rules, the check of the question and the fixed words that visitors get
            "prompt_fingerprint": fingerprint([rag_service.build_prompt("", {}), scope.CHECK_PROMPT, scope.EMERGENCY_WORDS,
                                               scope.OTHER_WORDS, scope.SMALL_TALK, scope.REFUSAL, scope.NOTICE]),
            "model": settings.HF_CHAT_MODEL if hosted else settings.DEFAULT_LLM_MODE,
            "model_settings": {
                "temperature": settings.HF_TEMPERATURE, "max_tokens": settings.HF_MAX_NEW_TOKENS,
                "reasoning_effort": settings.HF_REASONING_EFFORT,
                "fallback_providers": getattr(settings, "HF_FALLBACK_PROVIDERS", ""),
            } if hosted else {},
        }

    def _estimate(self, messages: List[Dict[str, str]], answer_tokens: float) -> float:
        """What a question may have cost. The check of the question is a small part, and covered by the high prices."""
        return sum(len(m["content"]) for m in messages) / CHARACTERS * PRICE_IN + answer_tokens * PRICE_OUT if self.costs_money else 0.0

    async def ask(self, patient: str, text: str) -> Answer:
        from service_chat.services import rag_service
        from service_chat.services.answer import NoAnswer, answer_question
        from service_chat.services.data_api import DBAPIError, PatientNotFoundError

        started = time.perf_counter()
        try:
            answer = await answer_question(self._data_api, patient, text, self._settings.DEFAULT_LLM_MODE)
        except (DBAPIError, PatientNotFoundError) as error:
            logger.error("An experiment couldn't read a record: %s", type(error).__name__)
            raise ChatFailed("The patient's record could not be read") from error
        except NoAnswer as error:  # The chat's own code has logged the details, which aren't for the page
            logger.error("An experiment got no answer: %s", error)
            may_have_cost = self._estimate(error.messages, self._settings.HF_MAX_NEW_TOKENS) + error.tools_usd
            raise ChatFailed("The model did not answer", may_have_cost) from error
        estimated = answer.cost_usd is None
        cost = self._estimate(answer.messages, len(answer.text) / CHARACTERS) if estimated else answer.cost_usd
        if estimated and answer.looked:  # What is known about the calls with tools isn't dropped with the rest
            cost += answer.looked.at_most_usd
        # With search by meaning on, the passages are part of what the chat was given, and are kept with the record
        snippets = [(m.title, m.text) for m in answer.search.matches] if answer.search else []
        record = {**answer.summary, "found_passages": snippets} if snippets else answer.summary
        shown = rag_service.build_prompt("", answer.summary, snippets=snippets)
        if answer.looked and answer.looked.results:  # What was looked up is part of what the chat was given too
            record = {**record, "looked_up": list(answer.looked.results)}
            shown = "\n\n".join([shown, *answer.looked.results])
        return Answer(answer.text, record, shown,
                      round(time.perf_counter() - started, 2), cost, estimated, answer.provider, answer.refused, answer.reason)


def open_chat(app) -> Optional[Chat]:
    """The chat in this process, or None on AWS, where it's a service of its own."""
    data_api = getattr(app.state, "data_api", None)
    return LiveChat(data_api) if data_api else None
