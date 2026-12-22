"""Chat log endpoints for storing and retrieving conversation logs."""
import uuid
from datetime import datetime
from typing import List, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from carepath_common.access import User, require_user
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
    prompt_version: Optional[int] = None


class RetrievalEventCreate(BaseModel):
    """A retrieval event during the conversation."""
    step_id: int
    query_type: str  # "db_query", "fts", "vector"
    query: str  # Description or actual query
    endpoint: Optional[str] = None  # e.g., "/patients/{mrn}/summary"
    latency_ms: Optional[float] = None
    results: Optional[List[dict]] = None  # For FTS/vector results
    record_count: Optional[int] = None  # For db_query results


class ChatLogCreate(BaseModel):
    """Request body for creating a new chat log."""
    patient_mrn: str
    channel: str = "api"  # "api", "web", etc.
    messages: List[MessageCreate]
    retrieval_events: Optional[List[RetrievalEventCreate]] = None
    trace_id: Optional[str] = None
    conversation_id: Optional[str] = None  # Auto-generated if not provided
    asked_by: Literal["patient", "admin"]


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


def _generate_conversation_id(patient_mrn: str) -> str:
    """Generate a unique conversation ID."""
    date_str = datetime.utcnow().strftime("%Y-%m-%d")
    short_uuid = uuid.uuid4().hex[:8]
    return f"CONV-{date_str}-{patient_mrn}-{short_uuid}"


@write_router.post("/chat-logs", response_model=ChatLogResponse, status_code=201)
async def create_chat_log(chat_log: ChatLogCreate, store: DataStore = Depends(get_store)):
    """
    Create a new chat log entry.

    This endpoint stores a conversation (single query/response) with metadata
    including messages and retrieval events.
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

    # Process messages - add timestamps if missing
    messages = []
    for msg in chat_log.messages:
        msg_dict = msg.model_dump(exclude_none=True)
        if "timestamp" not in msg_dict:
            msg_dict["timestamp"] = now
        messages.append(msg_dict)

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
        "trace_id": chat_log.trace_id
    }

    chat_log_doc["_id"] = await store.insert("chat_logs", chat_log_doc)

    return ChatLogResponse(**chat_log_doc)


@read_router.get("/chat-logs")
async def list_chat_logs(
    patient_mrn: Optional[str] = None,
    skip: int = Query(0, ge=0),
    limit: int = Query(10, ge=1, le=100),
    user: User = Depends(require_user),
    store: DataStore = Depends(get_store)
):
    """
    Chat logs, newest first. A patient always gets their own, whatever they ask for: only the questions they asked
    themselves, not the admin's questions about them.
    """
    whose = {"patient_mrn": user.mrn, "asked_by": "patient"} if user.role == "patient" else {"patient_mrn": patient_mrn}
    return await list_page(store, "chat_logs", skip, limit, sort_desc="started_at", **whose)


@read_router.get("/chat-logs/{conversation_id}")
async def get_chat_log(conversation_id: str, user: User = Depends(require_user), store: DataStore = Depends(get_store)):
    """Get a single chat log by conversation_id."""
    label = "Chat log with conversation ID"
    log = await get_own_or_404(user, store, "chat_logs", "conversation_id", conversation_id, label)
    if user.role == "patient" and log.get("asked_by") != "patient":
        raise HTTPException(status_code=404, detail=f"{label} {conversation_id} not found")
    return log
