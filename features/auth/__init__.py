"""Signing in as a synthetic patient or as the admin. There are no passwords: see docs/design-access.md."""
from contextlib import asynccontextmanager
from typing import Any, Dict, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from pydantic_settings import BaseSettings

from carepath_common.access import SESSION_COOKIE, User, current_user, session_id
from carepath_common.limits import RateLimiter, client_address
from features.addresses import settings as address_settings
from features.auth.sessions import SESSION_SECONDS
from features.base import Feature
from features.patient_record.overview import list_patients
from features.patient_record.record import CAREPATH, PatientRecord
from features.visitors import visitor
from service_db_api.db.base import DataStore, get_store

router = APIRouter()


class Settings(BaseSettings):
    LOGIN_MAX_PER_MINUTE: int = 120  # Per client address
    TRUST_X_FORWARDED_FOR: bool = False  # Only behind a proxy that appends the real client address

    class Config:
        env_file = ".env"
        case_sensitive = True
        extra = "ignore"


settings = Settings()


class Login(BaseModel):
    role: Literal["patient", "admin"]
    mrn: Optional[str] = Field(None, max_length=50)


async def _choices(store: DataStore) -> Dict[str, Dict[str, Any]]:
    """The patients CarePath itself added, by MRN. Never ones that a lab message created."""
    found = await list_patients(PatientRecord(store), source=CAREPATH)
    return {p["mrn"]: {key: p[key] for key in ("mrn", "name", "age")} for p in found}


async def _describe(user: User, store: DataStore) -> Dict[str, Any]:
    patient = (await _choices(store)).get(user.mrn) if user.role == "patient" else None
    return {"signed_in": True, "role": user.role, "patient": patient}


def _set_cookie(request: Request, response: Response, value: str, max_age: int) -> None:
    # Cloud Run handles HTTPS in front of the app, and says so in a header
    secure = "https" in (request.url.scheme, request.headers.get("x-forwarded-proto")) \
        or address_settings.APP_URL.startswith("https://")
    response.set_cookie(SESSION_COOKIE, value, max_age=max_age, path="/", httponly=True, samesite="lax", secure=secure)


@router.get("/options")
async def options(store: DataStore = Depends(get_store)):
    """Whom a visitor can sign in as."""
    return {"patients": list((await _choices(store)).values())}


@router.post("/login")
async def login(body: Login, request: Request, response: Response, store: DataStore = Depends(get_store)):
    """Sign in, replacing any earlier session."""
    request.app.state.login_limiter.check(
        client_address(request, settings.TRUST_X_FORWARDED_FOR), settings.LOGIN_MAX_PER_MINUTE, 0
    )
    if body.role == "patient" and body.mrn not in await _choices(store):
        raise HTTPException(status_code=400, detail="Choose one of the listed patients")
    user = User(body.role, body.mrn if body.role == "patient" else None)
    sessions = request.app.state.sessions
    await sessions.end(session_id(request))
    id = await sessions.start(user)
    _set_cookie(request, response, id, SESSION_SECONDS)
    visitor(request, response)  # Before the page asks for several things at once, which would each get another id
    answer = await _describe(user, store)
    if request.app.state.page_is_elsewhere:
        # The page is at another address, where this cookie doesn't reach, so it has to send the id itself
        answer["session"] = id
    return answer


@router.get("/me")
async def me(request: Request, response: Response, user: Optional[User] = Depends(current_user),
             store: DataStore = Depends(get_store)):
    """Who is signed in. Never an error, so the page can ask at any time."""
    if not user or user.role == "service":
        return {"signed_in": False}
    visitor(request, response)
    return await _describe(user, store)


@router.post("/logout", status_code=204)
async def logout(request: Request, response: Response):
    await request.app.state.sessions.end(session_id(request))
    _set_cookie(request, response, "", 0)


@asynccontextmanager
async def lifespan(app):
    app.state.login_limiter = RateLimiter("Too many sign-ins. Please wait a minute and try again.")
    yield


feature = Feature("auth", router, lifespan, checks_access_itself=True)
