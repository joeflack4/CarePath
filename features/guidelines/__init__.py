"""
The Guidelines page: the app passes the admin's calls on to the guideline search (service_guidelines/), with the key and a code for
the visitor's address, which the service counts for its limits. A cookie wouldn't do: a new one is had for the asking. Without GUIDE_SERVICE_URL and GUIDE_APP_KEY there is no search, and no tab. See docs/design-guidelines.md.
"""
import hashlib
import hmac
from contextlib import asynccontextmanager
from typing import Annotated, Any, Dict, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request
from pydantic import BaseModel, Field, StringConstraints

from carepath_common.access import require_admin
from carepath_common.limits import client_address
from carepath_common.settings import AppSettings
from features.base import Feature
from features.guidelines.client import GuideClient, access


class Settings(AppSettings):
    GUIDE_SERVICE_URL: str = ""
    GUIDE_APP_KEY: str = ""
    GUIDE_TIMEOUT_SECONDS: float = Field(60, gt=0)
    TRUST_X_FORWARDED_FOR: bool = False  # Only behind a proxy that appends the real client address


settings = Settings()

router = APIRouter(dependencies=[Depends(require_admin)])

Words = Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=500)]
# A document's id goes into the address, so it can't have a "/" or be made of dots only
DocumentId = Annotated[str, Path(max_length=200, pattern=r"^[A-Za-z0-9_][A-Za-z0-9_.:-]*$")]


class Question(BaseModel):
    question: Words


class Guide:
    """One request's way to the service: there is one only if it's set up."""

    def __init__(self, request: Request):
        self.client: Optional[GuideClient] = request.app.state.guidelines
        if not self.client:
            raise HTTPException(404, "Not found")
        address = client_address(request, settings.TRUST_X_FORWARDED_FOR)
        self.visitor = hmac.new(settings.GUIDE_APP_KEY.encode(), f"address|{address}".encode(), hashlib.sha256).hexdigest()

    async def ask(self, method: str, path: str, params: Optional[Dict[str, Any]] = None, body: Optional[Dict[str, Any]] = None):
        return await self.client.ask(method, f"/v1{path}", self.visitor, params, body)


@router.get("/status")
async def status(request: Request):
    """Whether there is a guideline search. Doesn't call it."""
    return {"available": request.app.state.guidelines is not None}


@router.post("/ask")
async def ask(body: Question, guide: Guide = Depends()):
    return await guide.ask("POST", "/ask", body=body.model_dump())


@router.get("/search")
async def search(q: Words, guide: Guide = Depends(), collection: Optional[Literal["guideline", "coverage"]] = None,
                 limit: int = Query(6, ge=1, le=10)):
    params = {"q": q, "collection": collection, "limit": limit}
    return await guide.ask("GET", "/search", {name: value for name, value in params.items() if value is not None})


@router.get("/documents")
async def documents(guide: Guide = Depends()):
    return await guide.ask("GET", "/documents")


@router.get("/documents/{id}")
async def document(id: DocumentId, guide: Guide = Depends()):
    return await guide.ask("GET", f"/documents/{id}")


@router.post("/keys")
async def make_key(guide: Guide = Depends()):
    """A personal key for the service's MCP server."""
    return await guide.ask("POST", "/keys")


@asynccontextmanager
async def lifespan(app):
    to = access(settings.GUIDE_SERVICE_URL, settings.GUIDE_APP_KEY)
    app.state.guidelines = GuideClient(to, settings.GUIDE_TIMEOUT_SECONDS) if to else None
    try:
        yield
    finally:
        if app.state.guidelines:
            await app.state.guidelines.close()


feature = Feature("guidelines", router, lifespan)
