"""Triage endpoint for AI-powered patient assistance."""
import time
from datetime import datetime
from typing import Optional, List, Dict, Any
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from carepath_common.access import User, check_patient, require_admin, require_user
from service_chat.config import settings
from service_chat.tracing import start_trace, log_span
from service_chat.scrub_phi import scrub
from service_chat.limits import limit_triage
from service_chat.services import llm_client, rag_service
from service_chat.services.hf_client import ModelUnavailable
from service_chat.services.data_api import DataApiClient, DBAPIError, PatientNotFoundError, get_data_api

router = APIRouter()

UNAVAILABLE = "The assistant is busy and could not answer. Please try again in a minute."


class TriageRequest(BaseModel):
    """Request model for triage endpoint."""
    patient_mrn: Optional[str] = Field(None, max_length=50)  # A patient may leave out their own
    query: str = Field(max_length=2000)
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


@router.get("/llm-modes", dependencies=[Depends(require_admin)])
async def llm_modes():
    """The LLM modes that callers may pick, and the one used if they don't."""
    return {"default": settings.DEFAULT_LLM_MODE, "allowed": settings.allowed_llm_modes()}


@router.post("/triage", response_model=TriageResponse, dependencies=[Depends(require_user), Depends(limit_triage)])
async def triage(
    request: TriageRequest, user: User = Depends(require_user), data_api: DataApiClient = Depends(get_data_api)
):
    """
    AI-powered triage endpoint.

    This endpoint:
    1. Receives a patient query
    2. Fetches patient summary from service_db_api
    3. Builds a RAG-enhanced prompt
    4. Generates a response using LLM (mock in MVP)
    5. Returns the response with tracing information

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

    # Start trace
    trace_id = start_trace()
    log_span(trace_id, "request_received", patient_mrn=request.patient_mrn)

    # Scrub PHI before logging (MVP: no-op, but structure is in place)
    scrubbed_request = scrub(request.dict())

    # Track retrieval events during this request
    retrieval_events: List[Dict[str, Any]] = []

    try:
        # Fetch patient summary from DB API
        start_time = time.time()
        log_span(trace_id, "db_api_patient_summary_start", patient_mrn=request.patient_mrn)

        try:
            patient_summary = await data_api.get_patient_summary(request.patient_mrn)
        except PatientNotFoundError:
            log_span(
                trace_id,
                "error",
                error_type="patient_not_found",
                patient_mrn=request.patient_mrn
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

        db_elapsed_ms = round((time.time() - start_time) * 1000, 2)
        log_span(
            trace_id,
            "db_api_patient_summary_end",
            elapsed_ms=db_elapsed_ms
        )

        # Record the retrieval event for patient summary fetch
        retrieval_events.append({
            "step_id": 1,
            "query_type": "db_query",
            "query": "Fetch patient summary by MRN",
            "endpoint": f"/patients/{request.patient_mrn}/summary",
            "latency_ms": db_elapsed_ms,
            "record_count": 1
        })

        # Build prompt using RAG service
        prompt = rag_service.build_prompt(request.query, patient_summary)

        # Generate LLM response
        start_time = time.time()
        log_span(trace_id, "llm_inference_start", llm_mode=llm_mode)

        try:
            llm_response = await llm_client.generate_response(
                llm_mode,
                request.query,
                patient_summary
            )
        except Exception as e:
            log_span(
                trace_id,
                "error",
                error_type="llm_error",
                error_message=str(e)
            )
            unavailable = isinstance(e, ModelUnavailable)
            raise HTTPException(
                status_code=503 if unavailable else 500,
                detail={
                    "error": UNAVAILABLE if unavailable else "Error generating response",
                    "trace_id": trace_id
                }
            )

        llm_elapsed_ms = round((time.time() - start_time) * 1000, 2)
        log_span(
            trace_id,
            "llm_inference_end",
            elapsed_ms=llm_elapsed_ms
        )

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
                "content": llm_response,
                "timestamp": now,
                "model_name": llm_mode,
                "latency_ms": llm_elapsed_ms
            }
        ]

        # Store chat log (non-blocking, errors are logged but don't fail the request)
        log_span(trace_id, "chat_log_storage_start")
        chat_log_result = await data_api.store_chat_log(
            patient_mrn=request.patient_mrn,
            messages=messages,
            asked_by=user.role,
            retrieval_events=retrieval_events,
            trace_id=trace_id,
            channel="api"
        )
        conversation_id = chat_log_result.get("conversation_id") if chat_log_result else None
        log_span(trace_id, "chat_log_storage_end", conversation_id=conversation_id)

        # Log completion
        log_span(trace_id, "request_completed")

        return TriageResponse(
            trace_id=trace_id,
            patient_mrn=request.patient_mrn,
            query=request.query,
            llm_mode=llm_mode,
            response=llm_response,
            inference_time_ms=llm_elapsed_ms,
            conversation_id=conversation_id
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
            error_message=str(e)
        )
        raise HTTPException(
            status_code=500,
            detail={
                "error": "An unexpected error occurred",
                "trace_id": trace_id
            }
        )
