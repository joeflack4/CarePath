"""Helpers shared by the read endpoints."""
from typing import Any, Dict, Optional

from fastapi import HTTPException

from service_db_api.db.base import DataStore, Record


async def list_page(
    store: DataStore, collection: str, skip: int, limit: int, **filters: Optional[str]
) -> Dict[str, Any]:
    """Return one page of a collection. Filters that are empty are ignored."""
    active = {field: value for field, value in filters.items() if value}
    return {
        "items": await store.find(collection, active, skip=skip, limit=limit),
        "total": await store.count(collection, active),
        "skip": skip,
        "limit": limit
    }


async def get_or_404(store: DataStore, collection: str, field: str, value: str, label: str) -> Record:
    """Return the record whose field has this value, or answer 404."""
    record = await store.find_one(collection, {field: value})
    if not record:
        raise HTTPException(status_code=404, detail=f"{label} {value} not found")
    return record
