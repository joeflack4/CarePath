"""Document endpoints."""
from typing import Optional

from fastapi import APIRouter, Depends, Query

from service_db_api.db.base import DataStore, get_store
from service_db_api.routers._listing import get_or_404, list_page

router = APIRouter()


@router.get("/documents")
async def list_documents(
    patient_mrn: Optional[str] = None,
    source_type: Optional[str] = None,
    skip: int = Query(0, ge=0),
    limit: int = Query(10, ge=1, le=100),
    store: DataStore = Depends(get_store)
):
    """List documents with optional filtering by patient MRN and source type."""
    return await list_page(
        store, "documents", skip, limit, patient_mrn=patient_mrn, source_type=source_type
    )


@router.get("/documents/{doc_id}")
async def get_document(doc_id: str, store: DataStore = Depends(get_store)):
    """Get a single document by doc_id."""
    return await get_or_404(store, "documents", "doc_id", doc_id, "Document with ID")


@router.get("/patients/{mrn}/documents")
async def list_patient_documents(mrn: str, store: DataStore = Depends(get_store)):
    """Get all documents for a specific patient."""
    documents = await store.find("documents", {"patient_mrn": mrn})
    return {
        "patient_mrn": mrn,
        "documents": documents,
        "count": len(documents)
    }
