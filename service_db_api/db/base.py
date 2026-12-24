"""The interface every data store implements."""
from typing import Any, Dict, List, Optional, Protocol, Sequence

from fastapi import Request

Record = Dict[str, Any]

# (collection, field, unique). Every store enforces the unique ones.
INDEXES = (
    ("patients", "mrn", True),
    ("encounters", "patient_mrn", False),
    ("encounters", "encounter_id", True),
    ("claims", "patient_mrn", False),
    ("claims", "claim_id", True),
    ("documents", "doc_id", True),
    ("documents", "patient_mrn", False),
    ("chat_logs", "conversation_id", True),
    ("chat_logs", "patient_mrn", False),
    ("providers", "provider_id", True),
    ("audit_logs", "event_id", True),
    # The shared patient record and the lab feed (features/)
    ("fhir_patients", "id", True),
    ("fhir_observations", "id", True),
    ("fhir_observations", "mrn", False),
    ("fhir_observations", "order", False),
    ("fhir_observations", "message_key", False),
    ("hl7_messages", "message_key", True),
    ("hl7_messages", "order_number", False),
    ("record_locks", "key", True),
    ("record_seeds", "key", True),
    # The agents' cases, what they did, and each visitor's switches (features/agents)
    ("agent_cases", "id", True),
    ("agent_cases", "visitor", False),
    ("agent_actions", "key", True),
    ("agent_actions", "case", False),
    ("agent_audit", "id", True),
    ("agent_audit", "case", False),
    ("agent_controls", "visitor", True),
    ("agent_decisions", "id", True),
    ("agent_decisions", "visitor", False),
    ("agent_inbox", "id", True),
    ("agent_inbox", "ref", True),
    ("agent_inbox", "visitor", False),
    ("agent_tests", "id", True),
    ("agent_tests", "key", True),
    ("agent_tests", "visitor", False),
    ("agent_queue", "id", True),
    ("agent_queue", "key", True),
    ("agent_queue", "visitor", False),
    ("agent_opinions", "id", True),
    # Experiments: runs, their conversations, what the chat knew, and what a day has cost (features/experiments)
    ("experiment_runs", "id", True),
    ("experiment_sessions", "id", True),
    ("experiment_sessions", "run", False),
    ("experiment_records", "key", True),
    ("experiment_days", "day", True),
    # How many questions each account asked the chat (features/limits)
    ("chat_limits", "key", True),
    ("chat_limits", "stopped", False),
    ("chat_limit_salts", "key", True),
    # Short-lived sign-in records (service_db_api/db/expiring.py)
    ("sessions", "key", True),
    ("smart_launches", "key", True),
    ("smart_requests", "key", True),
    ("smart_codes", "key", True),
    ("smart_tokens", "key", True),
    ("growth_sessions", "key", True),
)


class DuplicateRecordError(Exception):
    """Raised when inserting a record whose unique field is already taken."""


class DataStore(Protocol):
    """Storage for the CarePath collections. Records are returned with a string "_id"."""

    name: str

    async def connect(self) -> None: ...

    async def close(self) -> None: ...

    async def ping(self) -> Dict[str, Any]:
        """Return {"success": bool, "latency_ms": float, "error": str (on failure)}."""
        ...

    async def find(
        self,
        collection: str,
        filters: Optional[Record] = None,
        sort_desc: Optional[str] = None,
        skip: int = 0,
        limit: int = 0,
        leave_out: Sequence[str] = (),
    ) -> List[Record]:
        """Return records whose fields equal the filters. A limit of 0 means no limit. `leave_out` names big fields not to send."""
        ...

    async def find_one(self, collection: str, filters: Record) -> Optional[Record]: ...

    async def count(self, collection: str, filters: Optional[Record] = None) -> int: ...

    async def insert(self, collection: str, record: Record) -> str:
        """Store a record and return its new id. Raises DuplicateRecordError if a unique field is taken."""
        ...

    async def update_one(self, collection: str, filters: Record, changes: Record) -> Optional[Record]:
        """
        Set fields on one matching record, in a single step, and return it as it is afterwards.

        Returns None if nothing matches, so a filter on a version number makes a safe conditional update.
        """
        ...

    async def delete_one(self, collection: str, filters: Record) -> Optional[Record]:
        """Remove one matching record, in a single step, and return it. Only one caller can get it."""
        ...


def get_store(request: Request) -> DataStore:
    """FastAPI dependency: the store this app was created with."""
    return request.app.state.store
