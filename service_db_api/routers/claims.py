"""Claim endpoints."""
from typing import Optional

from fastapi import APIRouter, Depends, Query

from carepath_common.access import User, require_user
from service_db_api.db.base import DataStore, get_store
from service_db_api.routers._listing import get_own_or_404, list_page, listed_patient

router = APIRouter()


@router.get("/claims")
async def list_claims(
    skip: int = Query(0, ge=0),
    limit: int = Query(10, ge=1, le=100),
    patient_mrn: Optional[str] = None,
    user: User = Depends(require_user),
    store: DataStore = Depends(get_store)
):
    """List claims with optional filtering by patient MRN."""
    return await list_page(store, "claims", skip, limit, patient_mrn=listed_patient(user, patient_mrn))


@router.get("/claims/{claim_id}")
async def get_claim(claim_id: str, user: User = Depends(require_user), store: DataStore = Depends(get_store)):
    """Get a single claim by claim_id."""
    return await get_own_or_404(user, store, "claims", "claim_id", claim_id, "Claim with ID")
