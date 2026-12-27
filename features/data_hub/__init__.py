"""
The data hub's page: the app passes the admin's calls on to the hub (service_hub/), with the key, the visitor's workspace
and limits of its own. Without HUB_URL and HUB_APP_KEY there is no hub, and no tab. See docs/design-data-hub.md.
"""
from contextlib import asynccontextmanager
from typing import Any, Dict, Literal, Optional, Type, TypeVar
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, Field, ValidationError

from carepath_common.access import User, require_admin
from carepath_common.limits import RateLimiter, client_address
from carepath_common.settings import AppSettings
from features.base import Feature
from features.data_hub.client import HubClient, access
from features.data_hub.limits import FileLimits
from features.data_hub.minutes import Minutes
from features.visitors import visitor


class Settings(AppSettings):
    HUB_URL: str = ""
    HUB_APP_KEY: str = ""
    HUB_FILES_PER_MINUTE: int = Field(ge=0)
    HUB_FILES_PER_DAY: int = Field(ge=0)
    HUB_MAX_FILE_BYTES: int = Field(gt=0)
    HUB_MINUTES_PER_DAY: int = Field(ge=0)
    HUB_MINUTES_PER_VISITOR: int = Field(ge=0)
    HUB_FILES_PER_DAY_PER_VISITOR: int = Field(ge=0)
    HUB_READS_PER_MINUTE: int = Field(ge=0)
    HUB_TIMEOUT_SECONDS: float = Field(gt=0)
    HUB_START_TIMEOUT_SECONDS: float = Field(gt=0)
    TRUST_X_FORWARDED_FOR: bool = False  # Only behind a proxy that appends the real client address


settings = Settings()

router = APIRouter(dependencies=[Depends(require_admin)])

Kind = Literal["hl7", "eligibility", "claim"]
Status = Literal["received", "queued", "consumed", "valid", "mapped", "loaded", "rejected", "duplicate", "replayed", "dismissed"]
Topic = Literal["intake.hl7", "intake.eligibility", "intake.claims"]


class NewFile(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    text: str
    kind: Optional[Kind] = None


class Sample(BaseModel):
    kind: Kind
    what: Literal["good", "mistakes", "repeat"]


class Replay(BaseModel):
    raw: str


class Dismiss(BaseModel):
    note: Optional[str] = Field(None, max_length=500)


Body = TypeVar("Body", bound=BaseModel)


async def read_body(request: Request, model: Type[Body]) -> Body:
    """The JSON body, refused before it's parsed if it's much too big."""
    most = 2 * settings.HUB_MAX_FILE_BYTES + 2000  # Room for JSON's escapes around a file of the largest size
    too_big = HTTPException(413, f"The file is too big. The most is {settings.HUB_MAX_FILE_BYTES:,} bytes.")
    data = bytearray()
    async for chunk in request.stream():
        data += chunk
        if len(data) > most:
            raise too_big
    try:
        body = model.model_validate_json(bytes(data))
    except ValidationError:
        raise HTTPException(422, "The request isn't in the right form.") from None
    content = getattr(body, "text", None) or getattr(body, "raw", None) or ""
    if len(content.encode("utf-8", "replace")) > settings.HUB_MAX_FILE_BYTES:
        raise too_big
    return body


class Hub:
    """What one request needs to call the hub."""

    def __init__(self, request: Request, user: User = Depends(require_admin), workspace: str = Depends(visitor)):
        self.client: Optional[HubClient] = request.app.state.data_hub
        if not self.client:
            raise HTTPException(404, "Not found")
        self.request, self.user, self.workspace = request, user, workspace

    def address(self) -> str:
        return client_address(self.request, settings.TRUST_X_FORWARDED_FOR)

    def count_file(self) -> None:
        self.request.app.state.data_hub_files.check(
            self.address(), settings.HUB_FILES_PER_MINUTE, settings.HUB_FILES_PER_DAY, settings.HUB_FILES_PER_DAY_PER_VISITOR,
        )

    async def ask(self, method: str, path: str, params: Optional[Dict[str, Any]] = None, body: Optional[Dict[str, Any]] = None):
        state, address = self.request.app.state, self.address()
        if method == "GET" or path.endswith("/dismiss"):  # Everything that count_file doesn't count
            state.data_hub_reads.check(address, settings.HUB_READS_PER_MINUTE, 0)
        minutes = (settings.HUB_MINUTES_PER_DAY, address, settings.HUB_MINUTES_PER_VISITOR)
        await state.data_hub_minutes.use(*minutes)
        try:
            return await self.client.ask(method, f"/v1{path}", self.workspace, self.user.role, params, body)
        finally:
            await state.data_hub_minutes.use(*minutes, refuse=False)  # A slow call keeps the instance up longer


@router.get("/status")
async def status(request: Request, _: str = Depends(visitor)):
    """Whether there is a hub. Doesn't call it. The page asks this first, so that its cookie is there for the rest."""
    return {"available": request.app.state.data_hub is not None}


@router.post("/files", status_code=202)
async def send_file(hub: Hub = Depends()):
    body = await read_body(hub.request, NewFile)
    hub.count_file()
    return await hub.ask("POST", "/files", body=body.model_dump(exclude_none=True))


@router.post("/samples", status_code=202)
async def send_sample(body: Sample, hub: Hub = Depends()):
    hub.count_file()
    return await hub.ask("POST", "/samples", body=body.model_dump())


@router.get("/samples/{kind}/{what}")
async def sample(kind: Kind, what: Literal["good", "mistakes"], hub: Hub = Depends()):
    return await hub.ask("GET", f"/samples/{kind}/{what}")


@router.get("/overview")
async def overview(hub: Hub = Depends()):
    return await hub.ask("GET", "/overview")


@router.get("/records")
async def records(hub: Hub = Depends(), kind: Optional[Kind] = None, status: Optional[Status] = None,
                  limit: int = Query(50, ge=1, le=200), before: Optional[UUID] = None):
    params = {"kind": kind, "status": status, "limit": limit, "before": before and str(before)}
    return await hub.ask("GET", "/records", {name: value for name, value in params.items() if value is not None})


@router.get("/records/{id}")
async def record(id: UUID, hub: Hub = Depends()):
    return await hub.ask("GET", f"/records/{id}")


@router.post("/records/{id}/replay", status_code=202)
async def replay(id: UUID, hub: Hub = Depends()):
    body = await read_body(hub.request, Replay)
    hub.count_file()
    return await hub.ask("POST", f"/records/{id}/replay", body=body.model_dump())


@router.post("/records/{id}/dismiss")
async def dismiss(id: UUID, body: Dismiss, hub: Hub = Depends()):
    return await hub.ask("POST", f"/records/{id}/dismiss", body=body.model_dump(exclude_none=True))


@router.get("/topics/{name}/messages")
async def messages(name: Topic, hub: Hub = Depends(), limit: int = Query(10, ge=1, le=50)):
    return await hub.ask("GET", f"/topics/{name}/messages", {"limit": limit})


@asynccontextmanager
async def lifespan(app):
    to = access(settings.HUB_URL, settings.HUB_APP_KEY)
    app.state.data_hub = HubClient(to, settings.HUB_TIMEOUT_SECONDS, settings.HUB_START_TIMEOUT_SECONDS) if to else None
    app.state.data_hub_files = FileLimits()
    app.state.data_hub_reads = RateLimiter("Too many requests to the data hub. Please wait a minute and try again.")
    app.state.data_hub_minutes = Minutes(app.state.store)
    try:
        yield
    finally:
        if app.state.data_hub:
            await app.state.data_hub.close()


feature = Feature("data-hub", router, lifespan)
