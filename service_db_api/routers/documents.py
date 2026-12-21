"""Document endpoints."""
from typing import Optional

from fastapi import APIRouter, Depends, Query

from carepath_common.access import User, check_patient, require_user
from service_db_api.db.base import DataStore, get_store
from service_db_api.routers._listing import get_own_or_404, list_page, listed_patient

router = APIRouter()


@router.get("/documents")
async def list_documents(
    patient_mrn: Optional[str] = None,
    source_type: Optional[str] = None,
    skip: int = Query(0, ge=0),
    limit: int = Query(10, ge=1, le=100),
    user: User = Depends(require_user),
    store: DataStore = Depends(get_store)
):
    """List documents with optional filtering by patient MRN and source type."""
    return await list_page(
        store, "documents", skip, limit, patient_mrn=listed_patient(user, patient_mrn), source_type=source_type
    )


@router.get("/documents/{doc_id}")
async def get_document(doc_id: str, user: User = Depends(require_user), store: DataStore = Depends(get_store)):
    """Get a single document by doc_id."""
    return await get_own_or_404(user, store, "documents", "doc_id", doc_id, "Document with ID")


@router.get("/patients/{mrn}/documents")
async def list_patient_documents(
    mrn: str, user: User = Depends(require_user), store: DataStore = Depends(get_store)
):
    """Get all documents for a specific patient."""
    check_patient(user, mrn)
    documents = await store.find("documents", {"patient_mrn": mrn})
    return {
        "patient_mrn": mrn,
        "documents": documents,
        "count": len(documents)
    }
