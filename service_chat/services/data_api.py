"""Client for service_db_api.

Every deployment uses this client. When the DB API is a separate service, requests go over the network.
When both run in one process (service_combined), the client is given a transport that hands requests
straight to the DB API app.
"""
import logging
import re
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import quote

import httpx
from fastapi import HTTPException, Request

from carepath_common.access import SERVICE_HEADER, User

logger = logging.getLogger(__name__)


# What `read` may be asked for: one patient's record, and claims, which the caller narrows to the patient (tools/server.py)
READABLE = re.compile(r"/patient-record/patients/[^/?#]+|/patients/[^/?#]+/(?:encounters|documents)|/claims")


class PatientNotFoundError(Exception):
    """Raised when a patient is not found in the database."""


class DBAPIError(Exception):
    """Raised when there's an error communicating with the DB API."""


class DataApiClient:
    """Reads patient data from, and stores chat logs in, the DB API."""

    def __init__(self, base_url: str, service_token: str, transport: Optional[httpx.AsyncBaseTransport] = None):
        self._base_url = base_url
        self._service_token = service_token
        self._transport = transport

    def _http(self, timeout: float) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            base_url=self._base_url, transport=self._transport, timeout=timeout,
            headers={SERVICE_HEADER: self._service_token},
        )

    async def find_user(self, session: str) -> Optional[User]:
        """Ask the DB API, which keeps the sessions, who one belongs to."""
        try:
            async with httpx.AsyncClient(
                base_url=self._base_url, transport=self._transport, timeout=10.0
            ) as client:
                response = await client.get("/auth/me", headers={"Authorization": f"Bearer {session}"})
            response.raise_for_status()
            answer = response.json()
        except (httpx.HTTPError, httpx.InvalidURL, ValueError) as e:
            logger.error("Can't check a session with the DB API: %s", type(e).__name__)
            raise HTTPException(status_code=503, detail="Your sign-in can't be checked right now. Please try again.") from e
        if not answer["signed_in"]:
            return None
        return User(answer["role"], answer["patient"]["mrn"] if answer["patient"] else None)

    async def ask(self, user: User, address: str) -> Tuple[bool, Optional[Dict[str, Any]]]:
        """Have the DB API count a question: (may it be answered, where the account stands). Allowed if it can't tell."""
        try:
            async with self._http(timeout=10.0) as client:
                response = await client.post(
                    "/limits/questions", json={"role": user.role, "mrn": user.mrn, "address": address})
            response.raise_for_status()
            answer = response.json()
            return answer["allowed"], answer["usage"]
        except Exception as e:
            logger.error("The limit for each account can't be checked: %s", type(e).__name__)
            return True, None

    async def get_patient_summary(self, mrn: str) -> Dict[str, Any]:
        """
        Fetch a patient's demographics, encounters, claims and documents.

        Raises:
            PatientNotFoundError: If patient with given MRN is not found
            DBAPIError: If there's an error communicating with the DB API
        """
        try:
            async with self._http(timeout=30.0) as client:
                response = await client.get(f"/patients/{quote(mrn, safe='')}/summary")
        except httpx.RequestError as e:
            raise DBAPIError(f"Error communicating with DB API: {e}") from e

        if response.status_code == 404:
            raise PatientNotFoundError(f"Patient with MRN {mrn} not found")
        if response.status_code != 200:
            raise DBAPIError(f"DB API returned status {response.status_code}: {response.text}")
        return response.json()

    async def read(self, path: str, params: Optional[Dict[str, Any]] = None) -> Any:
        """One GET, for the tools (service_chat/tools), of a path in READABLE only. Raises DBAPIError."""
        if not READABLE.fullmatch(path):
            raise DBAPIError("Not a path that the tools may read")
        try:
            async with self._http(timeout=10.0) as client:
                response = await client.get(path, params=params)
        except httpx.RequestError as e:
            raise DBAPIError(f"Error communicating with DB API: {type(e).__name__}") from e
        if response.status_code != 200:
            raise DBAPIError(f"DB API returned status {response.status_code}")
        return response.json()

    async def get_chat_log(self, conversation_id: str) -> Optional[Dict[str, Any]]:
        """A conversation from the history, whoever it belongs to, or None. The caller checks whose it is. Raises DBAPIError."""
        try:
            async with self._http(timeout=10.0) as client:
                response = await client.get(f"/chat-logs/{quote(conversation_id, safe='')}")
        except httpx.RequestError as e:
            raise DBAPIError(f"Error communicating with DB API: {e}") from e
        if response.status_code == 404:
            return None
        if response.status_code != 200:
            raise DBAPIError(f"DB API returned status {response.status_code}: {response.text}")
        return response.json()

    async def store_chat_log(
        self,
        patient_mrn: str,
        messages: List[Dict[str, Any]],
        asked_by: str,
        retrieval_events: Optional[List[Dict[str, Any]]] = None,
        trace_id: Optional[str] = None,
        channel: str = "api",
        conversation_id: Optional[str] = None,
        notes: Optional[Dict[str, Any]] = None
    ) -> Optional[Dict[str, Any]]:
        """
        Store a question and its answer, in a new chat log or at the end of the one with this conversation_id.

        Returns the whole log, or None if storage failed.

        Storage isn't critical, so errors are logged rather than failing the triage response.
        """
        payload = {
            "patient_mrn": patient_mrn,
            "channel": channel,
            "messages": messages,
            "asked_by": asked_by,
            "retrieval_events": retrieval_events,
            "trace_id": trace_id
        }
        if notes:  # What the model gets instead of the oldest turns, for the next question
            payload["notes"] = notes
        path = f"/chat-logs/{quote(conversation_id, safe='')}/messages" if conversation_id else "/chat-logs"
        try:
            async with self._http(timeout=10.0) as client:
                response = await client.post(path, json=payload)
            if response.status_code == 201:
                return response.json()
            logger.error(
                "Failed to store chat log: status=%s, trace_id=%s",  # Its answer may quote the question
                response.status_code, trace_id
            )
        except Exception as e:
            logger.error("Error storing chat log: %s, trace_id=%s", type(e).__name__, trace_id)
        return None


def get_data_api(request: Request) -> DataApiClient:
    """FastAPI dependency: the DB API client this app was created with."""
    return request.app.state.data_api
