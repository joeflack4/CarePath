"""One record per patient, shared by growth and labs, and the API of the patient page."""
from contextlib import asynccontextmanager

from fastapi import APIRouter, Depends, HTTPException

from carepath_common.access import User, check_patient, require_admin, require_user
from features.base import Feature
from features.patient_record.overview import list_patients, patient_overview
from features.patient_record.record import PatientRecord
from features.patient_record.synthetic import seed_record
from service_db_api.db.base import DataStore, get_store

router = APIRouter()


@router.get("/patients", dependencies=[Depends(require_admin)])
async def patients(store: DataStore = Depends(get_store)):
    """The patients to choose from, children first."""
    return {"items": await list_patients(PatientRecord(store))}


@router.get("/patients/{mrn}")
async def patient(mrn: str, user: User = Depends(require_user), store: DataStore = Depends(get_store)):
    """A patient's details, latest growth, lab results by test, and timeline."""
    check_patient(user, mrn)
    overview = await patient_overview(PatientRecord(store), mrn)
    if not overview:
        raise HTTPException(status_code=404, detail="Patient not found")
    return overview


@asynccontextmanager
async def lifespan(app):
    await seed_record(PatientRecord(app.state.store))
    yield


feature = Feature("patient-record", router, lifespan)
