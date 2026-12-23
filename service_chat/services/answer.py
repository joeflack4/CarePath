"""
One question, from the record to what the visitor sees.

`/triage` and the experiments both call `answer_question`, so an experiment measures what visitors get. The caller adds what belongs
to it: the visitors' limit and the chat history.
"""
import asyncio
import logging
import time
from typing import Any, Dict, List, NamedTuple, Optional, Sequence

from service_chat.config import settings
from service_chat.services import llm_client, scope
from service_chat.services.conversation import Turn
from service_chat.services.data_api import DataApiClient
from service_chat.services.hf_client import ModelUnavailable
from service_chat.services.rag_service import OUT_OF_SCOPE, PROMPT_VERSION, build_messages

logger = logging.getLogger(__name__)


class ChatAnswer(NamedTuple):
    text: str  # Exactly what the visitor sees
    refused: bool  # Whether `text` is scope.REFUSAL
    reason: Optional[str]  # Why it was refused, or why there is a notice
    notice: Optional[str]  # What `text` starts with when this may be an emergency
    prompt_version: int
    model: str  # Which one was to answer
    provider: Optional[str]  # Who really did. None if nobody was asked, or it isn't a hosted model
    cost_usd: Optional[float]  # What the provider charged for all calls, the check included. None if it didn't say
    summary: Dict[str, Any]  # The record as it was for this question
    messages: List[Dict[str, str]]  # What the model gets for it
    record_ms: float  # How long reading the record took
    unchecked: bool  # The check couldn't be reached, so only the prompt and the fixed rules applied


class NoAnswer(Exception):
    """No model answered."""

    def __init__(self, busy: bool, messages: List[Dict[str, str]]):
        super().__init__("The model is busy" if busy else "The model failed")
        self.busy = busy  # Trying again may help
        self.messages = messages


def _sum(*costs: Optional[float]) -> Optional[float]:
    return None if None in costs else sum(costs)


async def answer_question(data_api: DataApiClient, mrn: str, question: str, mode: str, earlier: Sequence[Turn] = ()) -> ChatAnswer:
    """
    Answer a question about one patient, or refuse it if it doesn't belong in this app.

    `earlier` is the conversation so far. Every rule and check applies to each question, whatever came before.

    Raises PatientNotFoundError or DBAPIError if there is no record to answer from, and NoAnswer if no model answers.
    """
    started = time.perf_counter()
    summary = await data_api.get_patient_summary(mrn)
    record_ms = round((time.perf_counter() - started) * 1000, 2)
    messages = build_messages(question, summary, earlier)
    model = settings.HF_CHAT_MODEL.partition(":")[0] if mode == "hosted" else mode

    def answer(text: str, *, refused=False, reason=None, notice=None, cost: Optional[float] = 0.0, provider=None, unchecked=False):
        return ChatAnswer(text, refused, reason, notice, PROMPT_VERSION, model, provider, cost, summary, messages, record_ms, unchecked)

    if scope.by_rules(question) == scope.OTHER:  # So clear that no model needs to be asked
        return answer(scope.REFUSAL, refused=True, reason="The question has words that a fixed rule turns down")

    check, said = await asyncio.gather(
        scope.check(mode, question, [turn.question for turn in earlier]),
        llm_client.generate_response(mode, question, summary, earlier), return_exceptions=True)
    if isinstance(check, BaseException):
        raise check  # A mistake in our code. The check handles its own trouble
    failed = isinstance(said, BaseException)
    if failed:
        logger.error("No model answered: %s: %s", type(said).__name__, said)
    known = {"cost": None if failed else _sum(check.cost_usd, said.cost_usd), "provider": None if failed else said.provider,
             "unchecked": check.failed}

    emergency = check.kind == scope.EMERGENCY or (not failed and scope.sends_for_help(said.text))
    if check.kind == scope.OTHER and not emergency:
        return answer(scope.REFUSAL, refused=True, reason="The check of the question says that it doesn't belong here", **known)
    if failed and not emergency:
        raise NoAnswer(isinstance(said, ModelUnavailable), messages) from said

    if failed:
        problem = "No model answered"
    elif check.kind == scope.OTHER:
        problem = "The check of the question says that it doesn't belong here"
    elif OUT_OF_SCOPE in said.text:
        problem = "The model says that the question doesn't belong here"
    else:
        problem = scope.problem_in(said.text)

    if emergency:  # Never refused. Without a usable answer, the notice stands alone
        text = scope.NOTICE if problem else f"{scope.NOTICE}\n\n{said.text}"
        return answer(text, reason="The question may be about an emergency", notice=scope.NOTICE, **known)
    if problem:
        return answer(scope.REFUSAL, refused=True, reason=problem, **known)
    return answer(said.text, **known)
