"""A patient's inbox inside the app, and passing a request on to the clinic. Nothing is ever sent outside the app."""
from contextlib import asynccontextmanager
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from carepath_common.access import User, check_patient, require_user
from carepath_common.limits import RateLimiter, client_address
from carepath_common.settings import AppSettings
from features.agents import messages
from features.agents import settings as agent_settings
from features.agents.wording import NAMES
from features.base import Feature
from features.inbox.routing import choose
from features.patient_record.record import PatientRecord
from features.patient_record.resources import patient_name
from features.visitors import visitor
from service_db_api.db.base import get_store

router = APIRouter()


class Settings(AppSettings):
    INBOX_REQUESTS_PER_MINUTE: int
    INBOX_PASSED_ON_PER_DAY: int
    INBOX_MODEL_CHOICES_PER_DAY: int


settings = Settings()


def _limit(request: Request) -> None:
    request.app.state.inbox_limiter.check(client_address(request, agent_settings.TRUST_X_FORWARDED_FOR),
                                           settings.INBOX_REQUESTS_PER_MINUTE, 0)


@router.get("")
async def get_inbox(request: Request, patient: Optional[str] = None, user: User = Depends(require_user),
                    who: str = Depends(visitor)):
    """A patient's own messages. The admin names the patient."""
    mrn = user.mrn if user.role == "patient" else patient
    if not mrn:
        raise HTTPException(status_code=400, detail="Say which patient")
    check_patient(user, mrn)
    return await messages.inbox(request.app.state.agents.store, who, mrn)


@router.post("/{id}/read", status_code=204)
async def read(id: str, request: Request, user: User = Depends(require_user), who: str = Depends(visitor)):
    if user.role != "patient":
        raise HTTPException(status_code=403, detail="Only the patient can mark a message as read")
    if not await messages.mark_read(request.app.state.agents.store, who, user.mrn, id):
        raise HTTPException(status_code=404, detail="There is no such message")


class Text(BaseModel):
    text: str = Field(max_length=2000)


@router.post("/route", dependencies=[Depends(_limit)])
async def who_handles(body: Text, request: Request):
    """
    Who should handle this? The text goes to the model that the chat sent it to anyway, and isn't kept.

    It starts nothing: the page may offer a button.
    """
    model = request.app.state.quick_model
    try:
        request.app.state.choice_limiter.check("all", 0, settings.INBOX_MODEL_CHOICES_PER_DAY)
    except HTTPException:
        model = None
    return (await choose(model, body.text))._asdict()


class Ask(BaseModel):
    to: Literal["clinic", "person"]
    test: Optional[str] = Field(None, max_length=50)


@router.post("/requests", status_code=201, dependencies=[Depends(_limit)])
async def pass_on(body: Ask, request: Request, user: User = Depends(require_user), who: str = Depends(visitor),
                  store=Depends(get_store)):
    """Put a patient's request in the admin's queue. It holds the kind and a known test's name, never what was typed."""
    if user.role != "patient":
        raise HTTPException(status_code=403, detail="Only a patient can ask for this")
    if body.test is not None and body.test not in NAMES:
        raise HTTPException(status_code=400, detail="Choose a test that CarePath knows")
    request.app.state.passed_on_limiter.check("all", 0, settings.INBOX_PASSED_ON_PER_DAY)
    patient = await PatientRecord(store).patient(user.mrn)
    which = f": {body.test}" if body.test else ""
    title, reason = (f"Look for a missing result{which}", "The patient says that it hasn't arrived.") if body.to == "clinic" else (
        "A patient wants to hear from staff", "They asked in the chat for something that only staff can do.")
    await messages.ask_person(
        request.app.state.agents.store, who, "request", f"request:{user.mrn}:{body.to}:{body.test}", title=title, reason=reason,
        mrn=user.mrn, patient_name=patient_name(patient) if patient else None, to=body.to, test=body.test,
    )
    return {"passed_on": True}


@asynccontextmanager
async def lifespan(app):
    app.state.choice_limiter = RateLimiter()
    app.state.passed_on_limiter = RateLimiter()
    app.state.inbox_limiter = RateLimiter("Too many requests. Please wait a minute and try again.")
    yield


feature = Feature("inbox", router, lifespan)
