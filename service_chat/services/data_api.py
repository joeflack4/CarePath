"""Client for service_db_api.

Every deployment uses this client. When the DB API is a separate service, requests go over the network.
When both run in one process (service_combined), the client is given a transport that hands requests
straight to the DB API app.
"""
import logging
from typing import Any, Dict, List, Optional
from urllib.parse import quote

import httpx
from fastapi import Request

logger = logging.getLogger(__name__)


class PatientNotFoundError(Exception):
    """Raised when a patient is not found in the database."""


class DBAPIError(Exception):
    """Raised when there's an error communicating with the DB API."""


class DataApiClient:
    """Reads patient data from, and stores chat logs in, the DB API."""

    def __init__(self, base_url: str, transport: Optional[httpx.AsyncBaseTransport] = None):
        self._base_url = base_url
        self._transport = transport

    def _http(self, timeout: float) -> httpx.AsyncClient:
        return httpx.AsyncClient(base_url=self._base_url, transport=self._transport, timeout=timeout)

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

    async def store_chat_log(
        self,
        patient_mrn: str,
        messages: List[Dict[str, Any]],
        retrieval_events: Optional[List[Dict[str, Any]]] = None,
        trace_id: Optional[str] = None,
        channel: str = "api"
    ) -> Optional[Dict[str, Any]]:
        """
        Store a chat log. Returns it with its conversation_id, or None if storage failed.

        Storage isn't critical, so errors are logged rather than failing the triage response.
        """
        payload = {
            "patient_mrn": patient_mrn,
            "channel": channel,
            "messages": messages,
            "retrieval_events": retrieval_events,
            "trace_id": trace_id
        }
        try:
            async with self._http(timeout=10.0) as client:
                response = await client.post("/chat-logs", json=payload)
            if response.status_code == 201:
                return response.json()
            logger.error(
                "Failed to store chat log: status=%s, response=%s, trace_id=%s",
                response.status_code, response.text, trace_id
            )
        except Exception as e:
            logger.error("Error storing chat log: %s, trace_id=%s", e, trace_id)
        return None


def get_data_api(request: Request) -> DataApiClient:
    """FastAPI dependency: the DB API client this app was created with."""
    return request.app.state.data_api
