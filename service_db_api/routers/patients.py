"""Patient endpoints."""
from fastapi import APIRouter, Depends, Query

from service_db_api.db.base import DataStore, get_store
from service_db_api.routers._listing import get_or_404, list_page

router = APIRouter()


@router.get("/patients")
async def list_patients(
    skip: int = Query(0, ge=0),
    limit: int = Query(10, ge=1, le=100),
    store: DataStore = Depends(get_store)
):
    """List all patients with pagination."""
    return await list_page(store, "patients", skip, limit)


@router.get("/patients/{mrn}")
async def get_patient(mrn: str, store: DataStore = Depends(get_store)):
    """Get a single patient by MRN."""
    return await get_or_404(store, "patients", "mrn", mrn, "Patient with MRN")


@router.get("/patients/{mrn}/summary")
async def get_patient_summary(mrn: str, store: DataStore = Depends(get_store)):
    """
    Get comprehensive patient summary including:
    - Patient base record
    - Recent encounters
    - Recent claims
    - Key documents (care plans, etc.)

    This summary is designed to be used by service_chat for RAG context.
    """
    patient = await get_or_404(store, "patients", "mrn", mrn, "Patient with MRN")
    by_mrn = {"patient_mrn": mrn}
    encounters = await store.find("encounters", by_mrn, sort_desc="start", limit=10)
    claims = await store.find("claims", by_mrn, sort_desc="service_date", limit=10)
    documents = await store.find("documents", by_mrn, limit=20)

    return {
        "patient": patient,
        "recent_encounters": encounters,
        "recent_claims": claims,
        "documents": documents,
        "summary_metadata": {
            "mrn": mrn,
            "encounter_count": len(encounters),
            "claim_count": len(claims),
            "document_count": len(documents)
        }
    }
