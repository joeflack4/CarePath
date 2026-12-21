"""Claim endpoints."""
from typing import Optional

from fastapi import APIRouter, Depends, Query

from service_db_api.db.base import DataStore, get_store
from service_db_api.routers._listing import get_or_404, list_page

router = APIRouter()


@router.get("/claims")
async def list_claims(
    skip: int = Query(0, ge=0),
    limit: int = Query(10, ge=1, le=100),
    patient_mrn: Optional[str] = None,
    store: DataStore = Depends(get_store)
):
    """List claims with optional filtering by patient MRN."""
    return await list_page(store, "claims", skip, limit, patient_mrn=patient_mrn)


@router.get("/claims/{claim_id}")
async def get_claim(claim_id: str, store: DataStore = Depends(get_store)):
    """Get a single claim by claim_id."""
    return await get_or_404(store, "claims", "claim_id", claim_id, "Claim with ID")
