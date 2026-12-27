"""
The help assistant: a robot that answers questions about using the app from the user guide, a Help page, and the admin's
help desk. See docs/help-assistant.md.

The work is done by our copy of MultiPaaS. These routes check who asks, and pass the requests on. They're off without the
service's address and keys, and while the service has no help part.
"""
import hashlib
import logging
from contextlib import asynccontextmanager
from typing import Annotated, Any, Dict, List, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field

from carepath_common.access import User, require_admin, require_user
from carepath_common.limits import RateLimiter, client_address
from carepath_common.settings import AppSettings
from features.agents.service_client import PATIENCE, access
from features.base import Feature
from features.help.pages import pictures
from features.help.service import STATIC_FILES, HelpService, Unreachable
from features.visitors import visitor

logger = logging.getLogger(__name__)
router = APIRouter()
admin = APIRouter(dependencies=[Depends(require_admin)])

BUSY = "The help assistant is busy. Please try again in a minute."
Id = Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]{1,64}$")]


class Settings(AppSettings):
    # MultiPaaS, as for the agents (features/agents). All three or none: without them there is no help assistant
    AGENT_SERVICE_URL: str = ""
    AGENT_SERVICE_APP_KEY: str = ""
    AGENT_SERVICE_PASS_KEY: str = ""
    HELP_MAX_PER_MINUTE: int = Field(ge=0)
    HELP_SEARCHES_PER_MINUTE: int = Field(ge=0)
    HELP_MAX_PER_DAY: int = Field(ge=0)
    TRUST_X_FORWARDED_FOR: bool = False  # Only behind a proxy that appends the real client address


settings = Settings()


def _problem(status: int, words: str) -> JSONResponse:
    # "error" is what the service's page parts read, "detail" what this app's pages do
    return JSONResponse({"error": words, "detail": words}, status_code=status)


def _not_found() -> JSONResponse:
    return _problem(404, "Not found")


def _service(request: Request) -> Optional[HelpService]:
    service = request.app.state.help_service
    if service:
        service.send_docs_soon()  # If it didn't work when the app started
    return service


async def _pass_on(request: Request, method: str, path: str, user_id: Optional[str] = None, **more: Any) -> Any:
    """The service's answer to one request, for the page."""
    service = _service(request)
    if not service:
        return _not_found()
    if user_id:
        more["headers"] = {"X-User-Id": user_id}
    try:
        answer = await service.ask(method, path, **more)
        if answer.status_code < 300:
            return answer.json()
        status = answer.status_code
        # 401 or 403 would be about our key, and the page would take it to be about the visitor's session
        if status >= 500 or status in (401, 403):
            logger.error("The help service answered %s", status)
            return _problem(503, BUSY)
        words = answer.json().get("error")
        return _problem(status, words if isinstance(words, str) else "The help assistant didn't accept that")
    except (Unreachable, ValueError, AttributeError):
        return _problem(503, BUSY)


def _limit(request: Request, limiter: str, per_minute: int, per_day: int) -> Optional[JSONResponse]:
    try:
        getattr(request.app.state, limiter).check(client_address(request, settings.TRUST_X_FORWARDED_FOR), per_minute, per_day)
    except HTTPException as refused:
        return _problem(refused.status_code, refused.detail)
    return None


def asker(user: User = Depends(require_user), who: str = Depends(visitor)) -> str:
    """Who the service counts and lets rate. Many visitors share the made-up accounts, so it's the account and the browser."""
    return hashlib.sha256(f"{user.role}|{user.mrn or ''}|{who}".encode()).hexdigest()[:40]


@router.get("/config")
async def config(request: Request):
    """What the robot shows. {"enabled": false} while there is no help assistant, and then the page shows none."""
    service = _service(request)
    found = await service.config() if service else None
    return {**found, "enabled": True} if found is not None else {"enabled": False}


@router.get("/static/{name}")
async def static(name: str, request: Request):
    service = _service(request)
    content = await service.static(name) if service and name in STATIC_FILES else None
    return Response(content, media_type="text/javascript") if content is not None else _not_found()


@router.get("/media/{name}")
async def media(name: str, request: Request):
    path = request.app.state.help_pictures.get(name)
    return FileResponse(path) if path and _service(request) else _not_found()


@router.get("/search")
async def search(request: Request, q: str = Query(min_length=1, max_length=500), limit: int = Query(6, ge=1, le=10),
                 mode: Literal["both", "words", "meaning"] = "both"):
    return (_limit(request, "help_search_limiter", settings.HELP_SEARCHES_PER_MINUTE, 0)
            or await _pass_on(request, "GET", "/search", params={"q": q, "limit": limit, "mode": mode}))


@router.get("/articles")
async def articles(request: Request):
    return await _pass_on(request, "GET", "/articles")


@router.get("/articles/{slug}")
async def article(slug: Id, request: Request):
    return await _pass_on(request, "GET", f"/articles/{slug}")


class Turn(BaseModel):
    """One earlier message of the robot's chat."""
    role: Literal["user", "assistant"]
    content: str = Field(max_length=4000)


class Question(BaseModel):
    request_id: str = Field(min_length=1, max_length=100)
    question: str = Field(min_length=1, max_length=4000)
    kind: Literal["answer", "reply"] = "answer"
    history: List[Turn] = Field(default_factory=list, max_length=8)  # The robot sends its last 6


@router.post("/questions")
async def ask(body: Question, request: Request, wait: int = Query(25, ge=0, le=25),
              user: User = Depends(require_user), user_id: str = Depends(asker)):
    if body.kind == "reply":
        await require_admin(user)
    if not request.app.state.help_service:
        return _not_found()
    # Money: every question that gets through calls the models
    if refused := _limit(request, "help_limiter", settings.HELP_MAX_PER_MINUTE, settings.HELP_MAX_PER_DAY):
        return refused
    # The service answers a request id again with the same question, so each person's ids are kept apart
    sent = {**body.model_dump(), "user_id": user_id,
            "request_id": hashlib.sha256(f"{user_id}|{body.request_id}".encode()).hexdigest()[:40]}
    return await _pass_on(request, "POST", "/questions", user_id, json=sent, params={"wait": wait}, timeout=PATIENCE + wait)


@router.get("/questions/{id}")
async def question(id: Id, request: Request, wait: int = Query(0, ge=0, le=25), user_id: str = Depends(asker)):
    return await _pass_on(request, "GET", f"/questions/{id}", user_id, params={"wait": wait}, timeout=PATIENCE + wait)


class Rating(BaseModel):
    helpful: bool


@router.post("/questions/{id}/rating")
async def rating(id: Id, body: Rating, request: Request, user_id: str = Depends(asker)):
    return await _pass_on(request, "POST", f"/questions/{id}/rating", user_id, json=body.model_dump())


class Decision(BaseModel):
    decision: Literal["used", "edited", "discarded"]
    text: Optional[str] = Field(None, max_length=10_000)


@admin.post("/questions/{id}/decision")
async def decision(id: Id, body: Decision, request: Request):
    return await _pass_on(request, "POST", f"/questions/{id}/decision", json={**body.model_dump(exclude_none=True), "by": "admin"})


@admin.get("/report")
async def report(request: Request, days: int = Query(30, ge=1, le=365)):
    return await _pass_on(request, "GET", "/report", params={"days": days})


class Close(BaseModel):
    ids: List[Id] = Field(min_length=1, max_length=200)


@admin.post("/unanswered/close")
async def close(body: Close, request: Request):
    return await _pass_on(request, "POST", "/unanswered/close", json={"ids": body.ids, "by": "admin"})


router.include_router(admin)


@asynccontextmanager
async def lifespan(app):
    allowed = access(settings.AGENT_SERVICE_URL, settings.AGENT_SERVICE_APP_KEY, settings.AGENT_SERVICE_PASS_KEY)
    app.state.help_service = HelpService(allowed.url, allowed.app_key) if allowed else None
    app.state.help_pictures = pictures()
    app.state.help_limiter = RateLimiter("Too many questions. Please wait a minute and try again.")
    app.state.help_search_limiter = RateLimiter("Too many searches. Please wait a minute and try again.")
    if app.state.help_service:
        app.state.help_service.send_docs_soon()
    try:
        yield
    finally:
        if app.state.help_service:
            await app.state.help_service.close()


feature = Feature("help", router, lifespan)
