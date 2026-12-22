"""Patient endpoints."""
from fastapi import APIRouter, Depends, Query

from carepath_common.access import User, check_patient, require_admin, require_user
from features.patient_record.overview import as_chat_patient, care_context, chat_context
from features.patient_record.record import PatientRecord
from service_db_api.db.base import DataStore, Record, get_store
from service_db_api.routers._listing import get_or_404, list_page

router = APIRouter()


async def find_patient(store: DataStore, mrn: str) -> Record:
    """A CarePath patient, or one known only from the shared record (features/patient_record). Else answer 404."""
    return (
        await store.find_one("patients", {"mrn": mrn})
        or await as_chat_patient(PatientRecord(store), mrn)
        or await get_or_404(store, "patients", "mrn", mrn, "Patient with MRN")
    )


@router.get("/patients", dependencies=[Depends(require_admin)])
async def list_patients(
    skip: int = Query(0, ge=0),
    limit: int = Query(10, ge=1, le=100),
    store: DataStore = Depends(get_store)
):
    """List all patients with pagination."""
    return await list_page(store, "patients", skip, limit)


@router.get("/patients/{mrn}")
async def get_patient(mrn: str, user: User = Depends(require_user), store: DataStore = Depends(get_store)):
    """Get a single patient by MRN."""
    check_patient(user, mrn)
    return await find_patient(store, mrn)


@router.get("/patients/{mrn}/summary")
async def get_patient_summary(
    mrn: str, user: User = Depends(require_user), store: DataStore = Depends(get_store)
):
    """
    Get comprehensive patient summary including:
    - Patient base record
    - Recent encounters
    - Recent claims
    - Key documents (care plans, etc.)
    - Recent lab results and growth, from the shared record
    - Doctors seen at any visit, and upcoming appointments

    This summary is designed to be used by service_chat for RAG context.
    """
    check_patient(user, mrn)
    patient = await find_patient(store, mrn)
    by_mrn = {"patient_mrn": mrn}
    visits = await store.find("encounters", by_mrn, sort_desc="start")
    encounters = visits[:10]
    claims = await store.find("claims", by_mrn, sort_desc="service_date", limit=10)
    documents = await store.find("documents", by_mrn, limit=20)

    return {
        "patient": patient,
        "recent_encounters": encounters,
        "recent_claims": claims,
        "documents": documents,
        **await chat_context(PatientRecord(store), mrn),
        **await care_context(PatientRecord(store), mrn, visits),
        "summary_metadata": {
            "mrn": mrn,
            "encounter_count": len(encounters),
            "claim_count": len(claims),
            "document_count": len(documents)
        }
    }
