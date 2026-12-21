"""The interface every data store implements."""
from typing import Any, Dict, List, Optional, Protocol

from fastapi import Request

Record = Dict[str, Any]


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
    ) -> List[Record]:
        """Return records whose fields equal the filters. A limit of 0 means no limit."""
        ...

    async def find_one(self, collection: str, filters: Record) -> Optional[Record]: ...

    async def count(self, collection: str, filters: Optional[Record] = None) -> int: ...

    async def insert(self, collection: str, record: Record) -> str:
        """Store a record and return its new id."""
        ...


def get_store(request: Request) -> DataStore:
    """FastAPI dependency: the store this app was created with."""
    return request.app.state.store
