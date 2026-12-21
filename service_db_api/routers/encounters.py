"""Encounter endpoints."""
from typing import Optional

from fastapi import APIRouter, Depends, Query

from service_db_api.db.base import DataStore, get_store
from service_db_api.routers._listing import get_or_404, list_page

router = APIRouter()


@router.get("/encounters")
async def list_encounters(
    skip: int = Query(0, ge=0),
    limit: int = Query(10, ge=1, le=100),
    patient_mrn: Optional[str] = None,
    store: DataStore = Depends(get_store)
):
    """List encounters with optional filtering by patient MRN."""
    return await list_page(store, "encounters", skip, limit, patient_mrn=patient_mrn)


@router.get("/encounters/{encounter_id}")
async def get_encounter(encounter_id: str, store: DataStore = Depends(get_store)):
    """Get a single encounter by encounter_id."""
    return await get_or_404(store, "encounters", "encounter_id", encounter_id, "Encounter with ID")


@router.get("/patients/{mrn}/encounters")
async def list_patient_encounters(mrn: str, store: DataStore = Depends(get_store)):
    """Get all encounters for a specific patient, sorted by start date descending."""
    encounters = await store.find("encounters", {"patient_mrn": mrn}, sort_desc="start")
    return {
        "patient_mrn": mrn,
        "encounters": encounters,
        "count": len(encounters)
    }
