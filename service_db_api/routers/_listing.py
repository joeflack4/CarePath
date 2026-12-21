"""Helpers shared by the read endpoints."""
from typing import Any, Dict, Optional

from fastapi import HTTPException

from carepath_common.access import User, check_patient
from service_db_api.db.base import DataStore, Record


async def list_page(
    store: DataStore, collection: str, skip: int, limit: int, sort_desc: Optional[str] = None, **filters: Optional[str]
) -> Dict[str, Any]:
    """Return one page of a collection. Filters that are empty are ignored: get patient_mrn from listed_patient()."""
    active = {field: value for field, value in filters.items() if value}
    return {
        "items": await store.find(collection, active, sort_desc=sort_desc, skip=skip, limit=limit),
        "total": await store.count(collection, active),
        "skip": skip,
        "limit": limit
    }


def listed_patient(user: User, patient_mrn: Optional[str]) -> Optional[str]:
    """Whose records to list: a patient's own, or for others the patient they asked for, or None for everyone."""
    if user.role == "patient":
        check_patient(user, patient_mrn or user.mrn)
        return user.mrn
    return patient_mrn


async def get_own_or_404(
    user: User, store: DataStore, collection: str, field: str, value: str, label: str
) -> Record:
    """As get_or_404, for records that belong to a patient. Someone else's looks exactly like one that isn't there."""
    record = await store.find_one(collection, {field: value})
    if not record or not user.may_see(record.get("patient_mrn")):
        raise HTTPException(status_code=404, detail=f"{label} {value} not found")
    return record


async def get_or_404(store: DataStore, collection: str, field: str, value: str, label: str) -> Record:
    """Return the record whose field has this value, or answer 404."""
    record = await store.find_one(collection, {field: value})
    if not record:
        raise HTTPException(status_code=404, detail=f"{label} {value} not found")
    return record
