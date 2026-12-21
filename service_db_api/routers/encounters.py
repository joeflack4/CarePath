"""Encounter endpoints."""
from typing import Optional

from fastapi import APIRouter, Depends, Query

from carepath_common.access import User, check_patient, require_user
from service_db_api.db.base import DataStore, get_store
from service_db_api.routers._listing import get_own_or_404, list_page, listed_patient

router = APIRouter()


@router.get("/encounters")
async def list_encounters(
    skip: int = Query(0, ge=0),
    limit: int = Query(10, ge=1, le=100),
    patient_mrn: Optional[str] = None,
    user: User = Depends(require_user),
    store: DataStore = Depends(get_store)
):
    """List encounters with optional filtering by patient MRN."""
    return await list_page(store, "encounters", skip, limit, patient_mrn=listed_patient(user, patient_mrn))


@router.get("/encounters/{encounter_id}")
async def get_encounter(encounter_id: str, user: User = Depends(require_user), store: DataStore = Depends(get_store)):
    """Get a single encounter by encounter_id."""
    return await get_own_or_404(user, store, "encounters", "encounter_id", encounter_id, "Encounter with ID")


@router.get("/patients/{mrn}/encounters")
async def list_patient_encounters(
    mrn: str, user: User = Depends(require_user), store: DataStore = Depends(get_store)
):
    """Get all encounters for a specific patient, sorted by start date descending."""
    check_patient(user, mrn)
    encounters = await store.find("encounters", {"patient_mrn": mrn}, sort_desc="start")
    return {
        "patient_mrn": mrn,
        "encounters": encounters,
        "count": len(encounters)
    }
