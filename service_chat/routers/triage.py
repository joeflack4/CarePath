"""Triage endpoint for AI-powered patient assistance."""
import time
from datetime import datetime
from typing import Optional, List, Dict, Any
from fastapi import APIRouter, Depends, HTTPException, Request
from opentelemetry import trace
from pydantic import BaseModel, Field

from carepath_common.access import User, check_patient, require_admin, require_user
from carepath_common.conversations import MAX_TURNS, started_by, turns_in, turns_left
from carepath_common.telemetry import note, span
from service_chat.config import settings
from service_chat.tracing import start_trace, log_span
from service_chat.limits import count_question, limit_triage
from service_chat.services.answer import NoAnswer, answer_question
from service_chat.services.conversation import Past, past_of
from service_chat.services.data_api import DataApiClient, DBAPIError, PatientNotFoundError, get_data_api

router = APIRouter()

UNAVAILABLE = "The assistant is busy and could not answer. Please try again in a minute."
GONE = "This conversation can't be continued: it isn't in the history any more. Please start a new chat."
FULL = f"This conversation has reached its {MAX_TURNS} questions. Please start a new chat. This one stays in your history."


class TriageRequest(BaseModel):
    """Request model for triage endpoint."""
    patient_mrn: Optional[str] = Field(None, max_length=50)  # A patient may leave out their own
    query: str = Field(max_length=2000)
    conversation_id: Optional[str] = Field(None, min_length=1, max_length=100)  # To go on with a conversation. Without it, a new one starts
    llm_mode: Optional[str] = None  # Only the admin may choose. Without it, DEFAULT_LLM_MODE


class TriageResponse(BaseModel):
    """Response model for triage endpoint."""
    trace_id: str
    patient_mrn: str
    query: str
    llm_mode: str
    response: str
    inference_time_ms: float
    conversation_id: Optional[str] = None  # ID of stored chat log
    turn: Optional[int] = None  # Which question of the conversation this was. None: it couldn't be kept, so later ones won't know it
    turns_left: Optional[int] = None  # How many more questions this conversation may have
    summarized: int = 0  # How many of the oldest questions the model got only as notes. The history still has them all
    refused: bool = False  # The question doesn't belong here, so `response` is the fixed refusal
    notice: Optional[str] = None  # What `response` starts with when this may be an emergency
    reason: Optional[str] = None  # Why it was refused, or why there is a notice
    provider: Optional[str] = None  # Who served the model
    model: Optional[str] = None  # Which one, if it was a hosted one
    prompt_version: int
    usage: Optional[Dict[str, Any]] = None  # Where the account stands with its limit. None if there is none


@router.get("/llm-modes", dependencies=[Depends(require_admin)])
async def llm_modes():
    """The LLM modes that callers may pick, and the one used if they don't."""
    return {"default": settings.DEFAULT_LLM_MODE, "allowed": settings.allowed_llm_modes(), "hosted_model": settings.HF_CHAT_MODEL.partition(":")[0]}


async def _conversation(data_api: DataApiClient, user: User, mrn: str, conversation_id: str) -> Dict[str, Any]:
    """The conversation to go on with. Someone else's looks exactly like one that isn't there."""
    try:
        log = await data_api.get_chat_log(conversation_id)
    except DBAPIError as e:
        raise HTTPException(status_code=503, detail="The earlier questions can't be read right now. Please try again.") from e
    if not log or not started_by(log, user.role, mrn):
        raise HTTPException(status_code=404, detail=GONE)
    if not turns_left(log):
        raise HTTPException(status_code=409, detail=FULL)
    return log


@router.post("/triage", response_model=TriageResponse, dependencies=[Depends(require_user), Depends(limit_triage)])
async def triage(
    request: TriageRequest, http: Request, user: User = Depends(require_user), data_api: DataApiClient = Depends(get_data_api)
):
    """
    AI-powered triage endpoint.

    This endpoint:
    1. Receives a patient query
    2. Has the chat answer it from the patient's record, or refuse it (services/answer.py)
    3. Keeps both in the chat history, in the conversation it belongs to
    4. Returns the response with tracing information

    Args:
        request: Triage request with patient_mrn and query

    Returns:
        TriageResponse with AI-generated response and trace ID
    """
    if user.role == "patient" and request.patient_mrn is None:
        request.patient_mrn = user.mrn
    check_patient(user, request.patient_mrn)
    if request.patient_mrn is None:
        raise HTTPException(status_code=400, detail="Choose a patient")
    if request.llm_mode is not None and user.role != "admin":
        raise HTTPException(status_code=403, detail="Only the admin can choose the model")

    # Use the requested LLM mode if there is one, otherwise the default
    llm_mode = request.llm_mode if request.llm_mode is not None else settings.DEFAULT_LLM_MODE
    if llm_mode not in settings.allowed_llm_modes():
        raise HTTPException(status_code=400, detail=f"LLM mode '{llm_mode}' is not available here")

    # Only from our own history: what a browser says about earlier turns could be made up
    past = Past()
    if request.conversation_id is not None:
        past = past_of(await _conversation(data_api, user, request.patient_mrn, request.conversation_id))

    usage = await count_question(http, user)

    # Start trace
    trace_id = start_trace()
    note(trace.get_current_span(), trace_id=trace_id)  # The one in the answer and the log
    log_span(trace_id, "request_received", characters=len(request.query))  # Never the question itself

    # Track retrieval events during this request
    retrieval_events: List[Dict[str, Any]] = []

    try:
        start_time = time.time()
        log_span(trace_id, "answer_start", llm_mode=llm_mode)

        try:
            answer = await answer_question(data_api, request.patient_mrn, request.query, llm_mode, past)
        except PatientNotFoundError:
            log_span(
                trace_id,
                "error",
                error_type="patient_not_found"
            )
            raise HTTPException(
                status_code=404,
                detail={
                    "error": "Patient not found",
                    "trace_id": trace_id,
                    "patient_mrn": request.patient_mrn
                }
            )
        except DBAPIError as e:
            log_span(
                trace_id,
                "error",
                error_type="db_api_error",
                error_message=str(e)
            )
            raise HTTPException(
                status_code=500,
                detail={
                    "error": "Error fetching patient data",
                    "trace_id": trace_id
                }
            )
        except NoAnswer as e:
            log_span(
                trace_id,
                "error",
                error_type="llm_error",
                error_message=str(e.__cause__)
            )
            raise HTTPException(
                status_code=503 if e.busy else 500,
                detail={
                    "error": UNAVAILABLE if e.busy else "Error generating response",
                    "trace_id": trace_id
                }
            )

        elapsed_ms = round((time.time() - start_time) * 1000 - answer.record_ms, 2)  # Without reading the record
        log_span(
            trace_id,
            "answer_end",
            elapsed_ms=elapsed_ms,
            db_api_ms=answer.record_ms,
            refused=answer.refused,
            reason=answer.reason,
            unchecked=answer.unchecked,
            provider=answer.provider,
            prompt_version=answer.prompt_version,
            cost_usd=answer.cost_usd,
            tokens_in=answer.tokens_in,
            tokens_out=answer.tokens_out,
            summarized=answer.notes.questions,
            new_notes=answer.new_notes
        )

        # Record the retrieval event for patient summary fetch
        retrieval_events.append({
            "step_id": 1,
            "query_type": "db_query",
            "query": "Fetch patient summary by MRN",
            "endpoint": f"/patients/{request.patient_mrn}/summary",
            "latency_ms": answer.record_ms,
            "record_count": 1
        })
        if answer.search:  # Which passages, never their text
            retrieval_events.append({
                "step_id": 2,
                "query_type": "vector",
                "query": "Search by meaning in the patient's documents and visit notes" + (": failed" if answer.search.failed else ""),
                "latency_ms": answer.search.latency_ms,
                "results": [{"doc_id": m.source_id, "source": m.source, "chunk": m.chunk, "score": round(m.score, 4)}
                            for m in answer.search.matches],
                "record_count": len(answer.search.matches)
            })

        for call in answer.looked.calls if answer.looked else ():  # Which tool and how much it found, never what
            retrieval_events.append({
                "step_id": len(retrieval_events) + 1,
                "query_type": "tool",
                "query": call.tool,
                "arguments": call.arguments,
                "status": call.status,
                "latency_ms": call.latency_ms,
                "record_count": call.count
            })

        # Build messages for chat log storage
        now = datetime.utcnow().isoformat() + "Z"
        messages = [
            {
                "role": "user",
                "content": request.query,
                "timestamp": now
            },
            {
                "role": "assistant",
                "content": answer.text,
                "timestamp": now,
                "model_name": llm_mode,
                "latency_ms": elapsed_ms,
                "refused": answer.refused,
                "notice": answer.notice,
                "reason": answer.reason,
                "provider": answer.provider,
                "model": answer.model if answer.provider else None,
                "prompt_version": answer.prompt_version,
                "trace_id": trace_id,
                "tokens_in": answer.tokens_in,
                "tokens_out": answer.tokens_out,
                "characters_in": sum(len(message["content"]) for message in answer.messages)
                + (answer.looked.offered_characters if answer.looked and answer.looked.said else 0)
            }
        ]

        # Store chat log (non-blocking, errors are logged but don't fail the request)
        log_span(trace_id, "chat_log_storage_start")
        with span("chat: save"):
            chat_log_result = await data_api.store_chat_log(
                patient_mrn=request.patient_mrn,
                messages=messages,
                asked_by=user.role,
                retrieval_events=retrieval_events,
                trace_id=trace_id,
                channel="api",
                conversation_id=request.conversation_id,
                notes=answer.notes._asdict() if answer.new_notes else None
            )
        conversation_id = chat_log_result.get("conversation_id") if chat_log_result else request.conversation_id
        log_span(trace_id, "chat_log_storage_end", conversation_id=conversation_id)

        # Log completion
        log_span(trace_id, "request_completed")

        return TriageResponse(
            trace_id=trace_id,
            patient_mrn=request.patient_mrn,
            query=request.query,
            llm_mode=llm_mode,
            response=answer.text,
            inference_time_ms=elapsed_ms,
            conversation_id=conversation_id,
            turn=turns_in(chat_log_result) if chat_log_result else None,
            turns_left=turns_left(chat_log_result) if chat_log_result else None,
            summarized=answer.notes.questions,
            refused=answer.refused,
            notice=answer.notice,
            reason=answer.reason,
            provider=answer.provider,
            model=answer.model if answer.provider else None,
            prompt_version=answer.prompt_version,
            usage=usage
        )

    except HTTPException:
        # Re-raise HTTP exceptions
        raise
    except Exception as e:
        # Catch any unexpected errors
        log_span(
            trace_id,
            "error",
            error_type="unexpected_error",
            error_message=type(e).__name__  # Its text may quote the question
        )
        raise HTTPException(
            status_code=500,
            detail={
                "error": "An unexpected error occurred",
                "trace_id": trace_id
            }
        )
