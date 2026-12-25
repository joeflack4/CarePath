"""
One question, from the record to what the visitor sees.

`/triage` and the experiments both call `answer_question`, so an experiment measures what visitors get. The caller adds what belongs
to it: the visitors' limit and the chat history.
"""
import asyncio
import logging
import time
from typing import Any, Dict, List, NamedTuple, Optional

from opentelemetry.trace import SpanKind

from carepath_common.telemetry import note, span
from service_chat.config import settings
from service_chat.services import llm_client, scope, shorten, vector_context
from service_chat.services.conversation import Notes, Past
from service_chat.services.data_api import DataApiClient
from service_chat.services.hf_client import ModelUnavailable
from service_chat.services.rag_service import OUT_OF_SCOPE, PROMPT_VERSION, build_messages, in_full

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
    tokens_in: Optional[int] = None  # What the provider counted for the answer, without the other calls
    tokens_out: Optional[int] = None
    notes: Notes = Notes()  # What stood for the oldest turns of a long conversation
    new_notes: bool = False  # They were made for this question. The caller keeps them with the conversation
    search: Optional[vector_context.Found] = None  # What search by meaning found. None if it didn't search
    looked: Optional[Any] = None  # What happened with the tools (tools/loop.Looked). None if none were offered


def chat_tools() -> Optional[Any]:
    """The tool loop. Imported only while the switch is on, so nothing of it costs anything while it's off."""
    try:
        from service_chat.tools import loop
    except ImportError as error:
        logger.error("Tools are on, but can't be loaded (%s). See service_chat/requirements-mcp.txt", type(error).__name__)
        return None
    return loop


class NoAnswer(Exception):
    """No model answered."""

    def __init__(self, busy: bool, messages: List[Dict[str, str]], tools_usd: float = 0.0):
        super().__init__("The model is busy" if busy else "The model failed")
        self.tools_usd = tools_usd  # What the calls with tools may have cost
        self.busy = busy  # Trying again may help
        self.messages = messages


def _sum(*costs: Optional[float]) -> Optional[float]:
    return None if None in costs else sum(costs)


async def answer_question(data_api: DataApiClient, mrn: str, question: str, mode: str, past: Past = Past()) -> ChatAnswer:
    """
    Answer a question about one patient, or refuse it if it doesn't belong in this app.

    `past` is the conversation so far. Every rule and check applies to each question, whatever came before.

    Raises PatientNotFoundError or DBAPIError if there is no record to answer from, and NoAnswer if no model answers.
    """
    started = time.perf_counter()
    with span("chat: read the record"):
        summary = await data_api.get_patient_summary(mrn)
    record_ms = round((time.perf_counter() - started) * 1000, 2)
    told = shorten.Told(build_messages(question, summary), past.notes)
    model = settings.HF_CHAT_MODEL.partition(":")[0] if mode == "hosted" else mode
    found: Optional[vector_context.Found] = None
    looked = None

    def answer(text: str, *, refused=False, reason=None, notice=None, cost: Optional[float] = 0.0, provider=None, unchecked=False,
               tokens_in=None, tokens_out=None):
        return ChatAnswer(text, refused, reason, notice, PROMPT_VERSION, model, provider, cost, summary, told.messages, record_ms, unchecked,
                          tokens_in, tokens_out, told.notes, told.new, found, looked)

    ruled = scope.by_rules(question)
    if ruled == scope.OTHER:  # So clear that no model needs to be asked
        return answer(scope.REFUSAL, refused=True, reason="The question has words that a fixed rule turns down")

    async def shorten_and_answer():
        nonlocal told, found, looked
        snippets = []
        # The local models have no room for more than the record, and get neither passages nor more than the last turn
        if settings.ENABLE_VECTOR_CONTEXT and mode in ("hosted", "mock"):
            with span("chat: search by meaning") as step:
                found = await vector_context.find(mrn, question, in_full(summary))
                if found:
                    snippets = [(match.title, match.text) for match in found.matches]
                    note(step, matches=len(snippets), failed=found.failed)
            if snippets:
                told = shorten.Told(build_messages(question, summary, snippets=snippets), past.notes)
        if past.turns and mode in ("hosted", "mock"):  # The local models get only the last turn
            told = await shorten.tell(mode, question, summary, past, in_a_hurry=ruled == scope.EMERGENCY, snippets=snippets)
        with span("chat: answer", SpanKind.CLIENT, mode=mode, prompt_version=PROMPT_VERSION) as step:
            spent = 0.0
            # Only the hosted model can call tools. Somebody who may be in danger isn't kept waiting for a lookup
            if settings.ENABLE_CHAT_TOOLS and mode == "hosted" and ruled != scope.EMERGENCY:
                tools = chat_tools()
                looked = await tools.answer(data_api.read, mrn, summary, told.messages, no_lookup) if tools else None
                if looked:
                    note(step, lookups=len(looked.calls), stopped=looked.stopped)
                    spent = looked.cost_usd
            said = looked.said if looked and looked.said else None
            if said is None:  # Without tools: as the chat has always answered
                said = await llm_client.generate_response(mode, question, summary, past.turns, told.messages)
                said = said._replace(cost_usd=_sum(spent, said.cost_usd))
            note(step, model=said.model, provider=said.provider, tokens_in=said.tokens_in, tokens_out=said.tokens_out, cost_usd=said.cost_usd)
            return said

    async def no_lookup() -> bool:
        """The check found an emergency, or a question that is refused anyway: no time for tools."""
        return (await asyncio.shield(checking)).kind in (scope.EMERGENCY, scope.OTHER)

    async def check_question():
        with span("chat: check the question", SpanKind.CLIENT, mode=mode) as step:
            found = await scope.check(mode, question, [turn.question for turn in past.turns],
                                      [turn.question for turn in shorten.look_up(question, past.turns[:-scope.CHECK_EARLIER])])
            note(step, kind=found.kind, failed=found.failed, cost_usd=found.cost_usd)
            return found

    checking = asyncio.ensure_future(check_question())
    check, said = await asyncio.gather(checking, shorten_and_answer(), return_exceptions=True)
    if isinstance(check, BaseException):
        raise check  # A mistake in our code. The check handles its own trouble
    failed = isinstance(said, BaseException)
    if failed:
        logger.error("No model answered: %s: %s", type(said).__name__, said)
    known = {"cost": None if failed else _sum(check.cost_usd, said.cost_usd, told.cost_usd), "provider": None if failed else said.provider,
             "unchecked": check.failed, "tokens_in": None if failed else said.tokens_in, "tokens_out": None if failed else said.tokens_out}

    emergency = check.kind == scope.EMERGENCY or (not failed and scope.sends_for_help(said.text))
    if check.kind == scope.OTHER and not emergency:
        return answer(scope.REFUSAL, refused=True, reason="The check of the question says that it doesn't belong here", **known)
    if failed and not emergency:
        raise NoAnswer(isinstance(said, ModelUnavailable), told.messages, looked.at_most_usd if looked else 0.0) from said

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
