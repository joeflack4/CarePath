"""
The HTTP API (/v1, for CarePath's app) and the MCP server (/mcp, with personal keys), over one Service.

Questions and answers are never logged or stored. The database gets only the day's count and cost.
"""
import asyncio
import hmac
import logging
import re
import time
import uuid
from contextlib import asynccontextmanager
from datetime import date, datetime, timezone
from typing import Any, Dict, List, Literal, Optional

import asyncpg
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from starlette.exceptions import HTTPException as StarletteHTTPException

from carepath_common.limits import RateLimiter, client_address
from service_chat.vector.embedder import LocalEmbedder
from service_guidelines import keys, mcp_server, tools
from service_guidelines.agent import SECONDS, TOO_SLOW, Agent
from service_guidelines.model import ModelError, make_model
from service_guidelines.settings import MIN_KEY, Settings
from service_guidelines.store import Store
from service_guidelines.urls import at_sentence

logger = logging.getLogger(__name__)

NOTICE = "This is a demo, not medical advice, and no agency endorses it. Check the source before you rely on an answer."
VISITOR = re.compile(rb"[A-Za-z0-9_-]{8,128}")
HEADERS = [(b"cache-control", b"no-store"), (b"x-content-type-options", b"nosniff"), (b"x-frame-options", b"DENY"),
           (b"referrer-policy", b"no-referrer"), (b"content-security-policy", b"default-src 'none'; frame-ancestors 'none'"),
           (b"strict-transport-security", b"max-age=31536000")]
HEALTH_SECONDS, BODY_SECONDS = 30, 10  # The second: how long a request may take to arrive, as each holds one of the instance's places
BAD_KEYS_PER_MINUTE, MCP_REQUESTS_PER_MINUTE = 30, 90
PASSAGE_KEYS = ("n", "id", "document_id", "collection", "source", "number", "title", "section", "text", "url", "published", "version",
                "retrieved", "score")


class Question(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True, str_strip_whitespace=True)
    question: str = Field(min_length=3, max_length=500)


def _public(passage: Dict[str, Any], n: int) -> Dict[str, Any]:
    return {key: {**passage, "n": n}[key] for key in PASSAGE_KEYS}


class Service:
    """What both ways in share: the limits, the money and the agent."""

    def __init__(self, settings: Settings, store: Store, model: Any):
        self.settings, self.store, self.model = settings, store, model
        self.agent = Agent(store, model, settings.GUIDE_MAX_USD_PER_ASK)
        self.asks = RateLimiter()
        self.searches = RateLimiter("Too many searches. Please wait a minute and try again.")
        self.mcp_requests = RateLimiter("Too many requests. Please wait a minute and try again.")
        self.bad_keys = RateLimiter("Too many tries with a wrong key. Please wait a minute.")
        self.new_keys = RateLimiter()
        self._day, self._today = None, {}  # What each visitor had today: questions and keys
        self._health = (float("-inf"), {})
        self._documents: Dict[str, Any] = {}  # Of one revision, which they are kept for
        self._loading: Optional[asyncio.Task] = None
        self.mcp = None  # The MCP session manager, made at each start

    def start_loading(self) -> None:
        """In a thread, so that health answers at once. Requests wait for it."""
        self._loading = asyncio.create_task(asyncio.to_thread(self.store.embedder.load))
        self._loading.add_done_callback(
            lambda task: task.cancelled() or not task.exception() or logger.error("No embedding model: %s", type(task.exception()).__name__))

    async def ready(self) -> None:
        if self._loading is None or (self._loading.done() and self._loading.exception()):
            self.start_loading()  # Not there yet, or a download that failed: try again
        try:
            await asyncio.shield(self._loading)
        except Exception as error:
            raise HTTPException(503, "The search isn't ready. Please try again soon.") from error

    async def search(self, query: str, collection: Optional[str], limit: int, visitor: str) -> List[Dict[str, Any]]:
        self.searches.check(visitor, self.settings.GUIDE_SEARCHES_PER_MINUTE, self.settings.GUIDE_SEARCHES_PER_DAY)
        await self.ready()
        return [_public(p, n) for n, p in enumerate(await self.store.search(query, collection, limit), 1)]

    async def tool(self, name: str, arguments: Dict[str, Any], visitor: str) -> List[Dict[str, Any]]:
        self.searches.check(visitor, self.settings.GUIDE_SEARCHES_PER_MINUTE, self.settings.GUIDE_SEARCHES_PER_DAY)
        if name.startswith("search_"):
            await self.ready()
        return await tools.run(self.store, name, arguments)

    async def state(self) -> Dict[str, Any]:
        """The revision and the counts, asked at most every 30 seconds: health is open to anyone."""
        at, known = self._health
        if time.monotonic() - at > HEALTH_SECONDS:
            known = await asyncio.wait_for(self.store.state(), 8)
            self._health = (time.monotonic(), known)
        return known

    async def documents(self, visitor: str, document_id: Optional[str] = None) -> Any:
        """All documents, or one with its text. Kept in memory, since they're large and change only with a load."""
        self.searches.check(visitor, self.settings.GUIDE_SEARCHES_PER_MINUTE, self.settings.GUIDE_SEARCHES_PER_DAY)
        revision = (await self.state())["revision"]
        if self._documents.get("revision") != revision:
            self._documents = {"revision": revision}
        kept, key = self._documents, f"id:{document_id}" if document_id else "all"
        if key not in kept:
            found = await (self.store.document(document_id) if document_id else self.store.documents())
            if found is None:
                return None  # Not kept, or made-up ids would fill the memory
            kept[key] = found
        return kept[key]

    def _share(self, what: str, visitor: str, most: int) -> None:
        """Count one of a visitor's questions or keys today, or answer 429."""
        today = datetime.now(timezone.utc).date()
        if today != self._day:
            self._day, self._today = today, {}
        had = self._today.get((what, visitor), 0)
        if most and had >= most:
            raise HTTPException(429, f"You have reached today's limit of {what}. Please try again tomorrow.")
        self._today[(what, visitor)] = had + 1

    def _count(self, visitor: str) -> None:
        self.asks.check(visitor, self.settings.GUIDE_ASKS_PER_MINUTE, 0)
        self._share("questions", visitor, self.settings.GUIDE_ASKS_PER_DAY_PER_VISITOR)

    def new_key(self, visitor: str) -> tuple:
        self._share("keys", visitor, self.settings.GUIDE_KEYS_PER_DAY_PER_VISITOR)
        self.new_keys.check("keys", 0, self.settings.GUIDE_KEYS_PER_DAY)
        return keys.make(visitor, self.settings.GUIDE_KEY_DAYS, self.settings.GUIDE_APP_KEY)

    async def ask(self, question: str, visitor: str) -> Dict[str, Any]:
        began, settings = time.monotonic(), self.settings
        question = question.replace("\x00", " ").strip()
        self._count(visitor)
        await self.ready()
        day: date = datetime.now(timezone.utc).date()
        reserved = settings.GUIDE_MAX_USD_PER_ASK if any(self.model.prices) else 0.0
        refused = await self.store.reserve(day, reserved, settings.GUIDE_USD_PER_DAY, settings.GUIDE_ASKS_PER_DAY)
        if refused:
            raise HTTPException(429, "This demo has reached its daily limit. Please try again tomorrow.")
        spent: List[float] = []
        try:
            state = await asyncio.wait_for(self.agent.run(question, spent), SECONDS + 2)
        except asyncio.TimeoutError:
            state = {"reason": TOO_SLOW, "calls": len(spent)}
        finally:  # Shielded: a caller who goes away must not leave the money reserved
            await asyncio.shield(self.store.settle(day, reserved, sum(spent)))
        sentences, given = state.get("sentences") or [], {p["n"]: p for p in state.get("given") or []}
        reason = None if sentences else state.get("reason")
        order = list(dict.fromkeys(n for sentence in sentences for n in sentence.passages))
        renumbered = {old: new for new, old in enumerate(order, 1)}
        claims = {n: [s.text for s in sentences if n in s.passages] for n in order}
        cited = [_public({**given[old], "url": at_sentence(given[old]["url"], given[old]["text"], claims[old])}, new)
                 for old, new in renumbered.items()]
        return {
            "id": uuid.uuid4().hex, "question": question, "answered": bool(sentences),
            "sentences": [{"text": s.text, "passages": [renumbered[n] for n in s.passages]} for s in sentences],
            "passages": cited, "reason": reason,
            "trace": state.get("trace", []), "model": self.model.name, "calls": state.get("calls", 0),
            "cost_usd": round(sum(spent), 6), "seconds": round(time.monotonic() - began, 3), "notice": NOTICE,
        }


class Guard:
    """Asked before anything is read: the key, the size and, for /mcp, the SDK after them. No error leaves as more than words."""

    def __init__(self, app: Any, service: Service):
        self.app, self.service = app, service
        self.key = service.settings.GUIDE_APP_KEY.encode()

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        path, headers = scope["path"], dict(scope["headers"])
        started = False

        async def secured(message):
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
                ours = {name for name, _ in HEADERS}
                message = {**message, "headers": [*(h for h in message.get("headers", []) if h[0].lower() not in ours), *HEADERS]}
            await send(message)

        async def answer(status: int, detail: str, extra: Optional[Dict[str, str]] = None):
            await JSONResponse({"detail": detail}, status, extra)(scope, receive, secured)

        try:
            is_mcp = path in ("/mcp", "/mcp/")
            if is_mcp or path.startswith("/v1"):
                kind, _, token = headers.get(b"authorization", b"").partition(b" ")
                token = token.strip() if kind.lower() == b"bearer" else b""
                if is_mcp:
                    visitor = keys.visitor_of(token.decode("latin-1"), self.service.settings.GUIDE_APP_KEY)
                    if visitor is None:
                        client = client_address(Request(scope), self.service.settings.TRUST_X_FORWARDED_FOR)
                        self.service.bad_keys.check(client, BAD_KEYS_PER_MINUTE, 0)
                        return await answer(401, "A personal key is needed, and keys end after some days. Get one on the Guidelines page.",
                                            {"WWW-Authenticate": 'Bearer realm="carepath-guidelines"'})
                    self.service.mcp_requests.check(visitor, MCP_REQUESTS_PER_MINUTE, 0)
                    scope[mcp_server.VISITOR] = visitor
                else:
                    if not hmac.compare_digest(token, self.key):
                        return await answer(401, "Wrong key", {"WWW-Authenticate": "Bearer"})
                    if not VISITOR.fullmatch(headers.get(b"x-visitor", b"")):
                        return await answer(400, "The X-Visitor header must be 8 to 128 letters or digits")
                body, more = bytearray(), True
                try:
                    async with asyncio.timeout(BODY_SECONDS):
                        while more:
                            message = await receive()
                            if message["type"] == "http.disconnect":
                                return
                            body += message.get("body", b"")
                            more = message.get("more_body", False)
                            if len(body) > mcp_server.MAX_BODY:
                                return await answer(413, "That's too large")
                except TimeoutError:
                    return await answer(408, "The request took too long to arrive", {"Connection": "close"})
                sent, after = False, receive

                async def again():
                    nonlocal sent
                    if sent:
                        return await after()
                    sent = True
                    return {"type": "http.request", "body": bytes(body), "more_body": False}

                receive_next = again
                if is_mcp:
                    return await self.service.mcp.handle_request(scope, receive_next, secured)
                return await self.app(scope, receive_next, secured)
            await self.app(scope, receive, secured)
        except HTTPException as error:  # A limit, asked here
            await answer(error.status_code, error.detail)
        except Exception as error:  # Its words may hold a question or the database's address, so only its kind is logged
            logger.error("%s failed: %s", scope["method"], type(error).__name__)
            if not started:
                await answer(*_failure(error))


def _failure(error: Exception) -> tuple:
    down = isinstance(error, (OSError, asyncio.TimeoutError, asyncpg.PostgresError, asyncpg.InterfaceError))
    return (503, "The database can't be reached") if down else (500, "Something went wrong")


def create_app(settings: Optional[Settings] = None, embedder: Any = None, model: Any = None) -> FastAPI:
    settings = settings or Settings()
    if len(settings.GUIDE_APP_KEY) < MIN_KEY:
        raise ValueError(f"GUIDE_APP_KEY needs at least {MIN_KEY} characters")
    if not settings.GUIDE_DATABASE_URL:
        raise ValueError("GUIDE_DATABASE_URL is not set")
    store = Store(settings.GUIDE_DATABASE_URL, embedder or LocalEmbedder(settings.MODEL_CACHE_DIR), settings.GUIDE_SCHEMA)
    service = Service(settings, store, model or make_model(settings))

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        service.start_loading()
        sessions = mcp_server.manager(service, settings.GUIDE_PUBLIC_URL)  # It runs once, so each start makes its own
        async with sessions.run():
            service.mcp = sessions
            yield
        await store.close()
        await service.model.close()

    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
    app.state.service = service
    app.add_middleware(Guard, service=service)

    @app.exception_handler(StarletteHTTPException)
    async def refused(request: Request, error: StarletteHTTPException):
        return JSONResponse({"detail": error.detail}, error.status_code)

    @app.exception_handler(RequestValidationError)
    async def invalid(request: Request, error: RequestValidationError):
        fields = sorted({str(e["loc"][-1]) for e in error.errors()})  # Never what was sent
        return JSONResponse({"detail": f"Not valid: {', '.join(fields)}"}, 422)

    for kind in (OSError, asyncio.TimeoutError, asyncpg.PostgresError, asyncpg.InterfaceError):
        @app.exception_handler(kind)
        async def down(request: Request, error: Exception):
            logger.error("The database failed: %s", type(error).__name__)
            status, detail = _failure(error)
            return JSONResponse({"detail": detail}, status)

    @app.exception_handler(ModelError)
    async def no_model(request: Request, error: ModelError):
        return JSONResponse({"detail": str(error)}, 503)

    @app.get("/api/health")
    async def health():
        try:
            state = await service.state()
        except Exception as error:
            logger.error("Health: %s", type(error).__name__)
            raise HTTPException(503, "The database can't be reached") from None
        return {"status": "ok", "service": "guidelines", **state}

    @app.post("/v1/ask")
    async def ask(body: Question, request: Request):
        return await service.ask(body.question, request.headers["x-visitor"])

    @app.get("/v1/search")
    async def search(request: Request, q: str = Query(min_length=3, max_length=500),
                     collection: Optional[Literal["guideline", "coverage"]] = None, limit: int = Query(5, ge=1, le=10)):
        return {"passages": await service.search(q, collection, limit, request.headers["x-visitor"])}

    @app.get("/v1/documents")
    async def documents(request: Request):
        found, state = await service.documents(request.headers["x-visitor"]), await service.state()
        return {"documents": found, "revision": state["revision"],
                "counts": {"documents": state["documents"], "passages": state["passages"]}}

    @app.get("/v1/documents/{document_id}")
    async def document(document_id: str, request: Request):
        found = await service.documents(request.headers["x-visitor"], document_id)
        if not found:
            raise HTTPException(404, "There is no such document")
        return found

    @app.post("/v1/keys")
    async def new_key(request: Request):
        key, expires = service.new_key(request.headers["x-visitor"])
        return {"key": key, "expires_at": datetime.fromtimestamp(expires, timezone.utc).isoformat().replace("+00:00", "Z"),
                "url": settings.GUIDE_PUBLIC_URL.rstrip("/") + "/mcp"}

    return app
