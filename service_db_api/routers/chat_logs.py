"""Chat log endpoints for storing and retrieving conversation logs."""
import uuid
from datetime import datetime
from typing import List, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from carepath_common.access import User, require_user
from carepath_common.conversations import started_by, turns_left
from service_db_api.db.base import DataStore, get_store
from service_db_api.routers._listing import get_own_or_404, list_page

# Separate routers, so that a public deployment can leave out the writes
read_router = APIRouter()
write_router = APIRouter()


# --- Pydantic Models for Chat Log Creation ---

class MessageCreate(BaseModel):
    """A single message in the conversation."""
    role: str  # "user" or "assistant"
    content: str
    timestamp: Optional[str] = None  # ISO format, auto-set if not provided
    model_name: Optional[str] = None  # For assistant messages
    latency_ms: Optional[float] = None  # For assistant messages
    refused: Optional[bool] = None  # The question didn't belong in the app, and `content` is the fixed refusal
    notice: Optional[str] = None  # What `content` starts with when the question may be about an emergency
    reason: Optional[str] = None  # Why it was refused, or why there is a notice
    provider: Optional[str] = None  # Who served the model
    model: Optional[str] = None  # Which one. `model_name` has the mode
    prompt_version: Optional[int] = None
    trace_id: Optional[str] = None  # Of this question. The log's own is of its first
    tokens_in: Optional[int] = None  # As the provider counted them, and the length of the same text, so the next question's can be worked out
    tokens_out: Optional[int] = None
    characters_in: Optional[int] = None


class Notes(BaseModel):
    """What the model gets instead of the oldest questions and answers of a long conversation. The messages stay as they are."""
    text: str = Field(max_length=2000)
    questions: int = Field(ge=1)  # How many questions, from the first


class RetrievalEventCreate(BaseModel):
    """A retrieval event during the conversation."""
    step_id: int
    query_type: str  # "db_query", "fts", "vector", "tool"
    query: str  # Description or actual query
    endpoint: Optional[str] = None  # e.g., "/patients/{mrn}/summary"
    latency_ms: Optional[float] = None
    results: Optional[List[dict]] = None  # For FTS/vector results
    record_count: Optional[int] = None  # For db_query and tool results
    arguments: Optional[dict] = None  # Of a tool call, only those that passed the tool's checks
    status: Optional[str] = None  # Of a tool call: "ok", "refused", "failed" or "over_limit"


class ChatLogCreate(BaseModel):
    """Request body for creating a new chat log."""
    patient_mrn: str
    channel: str = "api"  # "api", "web", etc.
    messages: List[MessageCreate]
    retrieval_events: Optional[List[RetrievalEventCreate]] = None
    trace_id: Optional[str] = None
    conversation_id: Optional[str] = None  # Auto-generated if not provided
    asked_by: Literal["patient", "admin"]


class ChatLogAppend(BaseModel):
    """Request body for adding a question and its answer to a chat log."""
    patient_mrn: str  # Both must be the log's own
    asked_by: Literal["patient", "admin"]
    messages: List[MessageCreate] = Field(min_length=1)
    retrieval_events: Optional[List[RetrievalEventCreate]] = None
    notes: Optional[Notes] = None


class ChatLogResponse(BaseModel):
    """Response after creating a chat log."""
    id: str = Field(alias="_id")
    conversation_id: str
    patient_mrn: str
    channel: str
    asked_by: str
    started_at: str
    ended_at: str
    messages: List[dict]
    retrieval_events: Optional[List[dict]] = None
    trace_id: Optional[str] = None

    class Config:
        populate_by_name = True


APPEND_TRIES = 20  # Another question of the same conversation may be added in between


def _with_times(messages: List[MessageCreate], now: str) -> List[dict]:
    return [{"timestamp": now, **message.model_dump(exclude_none=True)} for message in messages]


def _generate_conversation_id(patient_mrn: str) -> str:
    """Generate a unique conversation ID."""
    date_str = datetime.utcnow().strftime("%Y-%m-%d")
    short_uuid = uuid.uuid4().hex[:8]
    return f"CONV-{date_str}-{patient_mrn}-{short_uuid}"


@write_router.post("/chat-logs", response_model=ChatLogResponse, status_code=201)
async def create_chat_log(chat_log: ChatLogCreate, store: DataStore = Depends(get_store)):
    """
    Create a new chat log entry.

    This endpoint stores the first question of a conversation and its answer, with metadata
    including retrieval events. Later ones are added with POST /chat-logs/{conversation_id}/messages.
    """
    # Validate messages are not empty
    if not chat_log.messages:
        raise HTTPException(
            status_code=400,
            detail="Messages array cannot be empty"
        )

    # Generate conversation_id if not provided
    conversation_id = chat_log.conversation_id or _generate_conversation_id(chat_log.patient_mrn)

    # Get current timestamp
    now = datetime.utcnow().isoformat() + "Z"

    messages = _with_times(chat_log.messages, now)

    # Process retrieval events
    retrieval_events = None
    if chat_log.retrieval_events:
        retrieval_events = [evt.model_dump(exclude_none=True) for evt in chat_log.retrieval_events]

    # Build the document
    chat_log_doc = {
        "conversation_id": conversation_id,
        "patient_mrn": chat_log.patient_mrn,
        "channel": chat_log.channel,
        "asked_by": chat_log.asked_by,
        "started_at": now,
        "ended_at": now,
        "messages": messages,
        "retrieval_events": retrieval_events,
        "trace_id": chat_log.trace_id,
        "version": 1  # Goes up with each change, so that two at once can't overwrite each other
    }

    chat_log_doc["_id"] = await store.insert("chat_logs", chat_log_doc)

    return ChatLogResponse(**chat_log_doc)


@write_router.post("/chat-logs/{conversation_id}/messages", response_model=ChatLogResponse, status_code=201)
async def add_to_chat_log(conversation_id: str, more: ChatLogAppend, store: DataStore = Depends(get_store)):
    """Add a question and its answer to the end of a conversation. Nothing that is there already is ever changed."""
    for _ in range(APPEND_TRIES):
        log = await store.find_one("chat_logs", {"conversation_id": conversation_id})
        if not log or not started_by(log, more.asked_by, more.patient_mrn):
            raise HTTPException(status_code=404, detail=f"Chat log with conversation ID {conversation_id} not found")
        now, version = datetime.utcnow().isoformat() + "Z", log.get("version")  # Older logs have none, which matches None
        events = [event.model_dump(exclude_none=True) for event in more.retrieval_events or []]
        notes = log.get("notes")
        if more.notes and more.notes.questions > (notes or {}).get("questions", 0):  # Two tabs at once: the longer reach wins
            notes = more.notes.model_dump()
        changed = await store.update_one("chat_logs", {"conversation_id": conversation_id, "version": version}, {
            "messages": [*log["messages"], *_with_times(more.messages, now)],
            "retrieval_events": [*(log.get("retrieval_events") or []), *events] or None,
            "ended_at": now,
            **({"notes": notes} if notes else {}),
            "version": (version or 0) + 1,
        })
        if changed:
            return ChatLogResponse(**changed)
    raise HTTPException(status_code=409, detail="The conversation kept changing. Please try again.")


def _shown(log: dict) -> dict:
    return {**{field: value for field, value in log.items() if field != "version"}, "turns_left": turns_left(log)}


@read_router.get("/chat-logs")
async def list_chat_logs(
    patient_mrn: Optional[str] = None,
    skip: int = Query(0, ge=0),
    limit: int = Query(10, ge=1, le=100),
    user: User = Depends(require_user),
    store: DataStore = Depends(get_store)
):
    """
    Chat logs, one for each conversation, the last used first. A patient always gets their own, whatever they ask for: only the questions they asked
    themselves, not the admin's questions about them.
    """
    whose = {"patient_mrn": user.mrn, "asked_by": "patient"} if user.role == "patient" else {"patient_mrn": patient_mrn}
    page = await list_page(store, "chat_logs", skip, limit, sort_desc="ended_at", **whose)
    return {**page, "items": [_shown(log) for log in page["items"]]}


@read_router.get("/chat-logs/{conversation_id}")
async def get_chat_log(conversation_id: str, user: User = Depends(require_user), store: DataStore = Depends(get_store)):
    """Get a single chat log by conversation_id."""
    label = "Chat log with conversation ID"
    log = await get_own_or_404(user, store, "chat_logs", "conversation_id", conversation_id, label)
    if user.role == "patient" and log.get("asked_by") != "patient":
        raise HTTPException(status_code=404, detail=f"{label} {conversation_id} not found")
    return _shown(log)
