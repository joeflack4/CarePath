"""
The hub's HTTP API, for the app only. Run it as service_hub.api:app.

It takes files, cuts them into records, keeps them and publishes them to Kafka, and shows where each one is.
"""
import asyncio
import hmac
import json
import logging
import re
import uuid
from contextlib import asynccontextmanager
from typing import Any, Dict, Literal, Optional

import asyncpg
import httpx
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from starlette.exceptions import HTTPException as StarletteHTTPException

from carepath_common.web import configure_logging
from features.lab_feed import mllp as framing
from service_hub import intake, kafka, mllp, records, samples
from service_hub.db import connect, event
from service_hub.settings import MIN_KEY, Settings

logger = logging.getLogger(__name__)
Kind = Literal["hl7", "eligibility", "claim"]
PUBLISH_EVERY, CLEAN_EVERY = 5.0, 600.0  # Seconds
LOOKS_AT_ONCE = 2  # Calls that read from Kafka
CACHE_SECONDS = 2.0  # For what the overview asks of Kafka and Airflow
WORKSPACE = re.compile(rb"[A-Za-z0-9]{32,64}")

COLUMNS = (
    'r.id, r.kind, r.status, r.summary, f.name AS file_name, r.line, r.reasons, r.warnings, r.rejected_by, r.attempt, r.replay_of, '
    'r.replaced_by, r.run_id, r.topic, r.partition, r."offset", r.received_at, r.updated_at'
)


class FileIn(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)
    name: str = Field(min_length=1, max_length=200)
    text: str
    kind: Optional[Kind] = None


class SampleIn(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)
    kind: Kind
    what: Literal["good", "mistakes", "repeat"]


class Replay(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)
    raw: str


class Dismiss(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)
    note: str = Field("", max_length=500)


class Guard:
    """Asked before anything of /v1 is read: the key, the workspace and the size. And no error leaves as more than words."""

    def __init__(self, app: Any, key: str, max_body: int):
        self.app, self.key, self.max_body = app, key.encode(), max_body

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)

        async def answer(status: int, detail: str):
            await JSONResponse({"detail": detail}, status, {"Cache-Control": "no-store"})(scope, receive, send)

        if scope["path"].startswith("/v1"):
            headers = dict(scope["headers"])
            kind, _, key = headers.get(b"authorization", b"").partition(b" ")
            if kind.lower() != b"bearer" or not hmac.compare_digest(key.strip(), self.key):
                return await answer(401, "Wrong key")
            if not WORKSPACE.fullmatch(headers.get(b"x-workspace", b"")):
                return await answer(400, "The X-Workspace header must be 32 to 64 letters or digits")
            body, more = b"", True
            while more:
                message = await receive()
                if message["type"] == "http.disconnect":
                    return
                body, more = body + message.get("body", b""), message.get("more_body", False)
                if len(body) > self.max_body:
                    return await answer(413, "That's too large")
            sent = False

            async def again():
                nonlocal sent
                if sent:
                    return await receive()
                sent = True
                return {"type": "http.request", "body": body, "more_body": False}
        else:
            again = receive

        started = False

        async def watched(message):
            nonlocal started
            started = started or message["type"] == "http.response.start"
            await send(message)

        try:
            await self.app(scope, again, watched)
        except Exception as error:  # Its words may hold what a record says, so only its kind is logged
            logger.error("%s %s failed: %s", scope["method"], scope["path"], type(error).__name__)
            if not started:
                down = isinstance(error, (OSError, asyncpg.PostgresConnectionError, asyncpg.InterfaceError))
                await answer(503 if down else 500, "The database can't be reached" if down else "Something went wrong")


class Who:
    def __init__(self, request: Request):
        self.workspace = request.headers["x-workspace"]
        name = "".join(c for c in request.headers.get("x-user", "") if c.isprintable()).strip()
        self.name = name[:100] or "someone"


def _plain(row: asyncpg.Record) -> Dict[str, Any]:
    """A database row as JSON can say it."""
    found = {}
    for key, value in row.items():
        found[key] = str(value) if isinstance(value, uuid.UUID) else value.isoformat() if hasattr(value, "isoformat") else value
    return found


def _id(text: str) -> uuid.UUID:
    try:
        return uuid.UUID(text)
    except ValueError:
        raise HTTPException(404, "There is no such record") from None


def create_app(settings: Optional[Settings] = None, broker: Any = None, background: bool = True) -> FastAPI:
    settings = settings or Settings()
    if len(settings.HUB_APP_KEY) < MIN_KEY:
        raise ValueError(f"HUB_APP_KEY needs at least {MIN_KEY} characters")
    broker = broker or kafka.Kafka(settings.HUB_KAFKA)
    looking = asyncio.Semaphore(LOOKS_AT_ONCE)
    cache: Dict[str, tuple] = {}
    caching: Dict[str, asyncio.Lock] = {}

    async def look(call, *values) -> Any:
        """A read of Kafka, in a thread. Only a few at a time, so that many visitors can't tie up the hub."""
        async with looking:
            return await asyncio.to_thread(call, *values)

    async def cached(name: str, make) -> Any:
        """What `make` gave in the last CACHE_SECONDS. Many who ask at once get one call."""
        loop = asyncio.get_running_loop()
        async with caching.setdefault(name, asyncio.Lock()):
            if name not in cache or loop.time() - cache[name][0] >= CACHE_SECONDS:
                value = await make()
                cache[name] = (loop.time(), value)
            return cache[name][1]

    async def keep_going(pool: asyncpg.Pool) -> None:
        """Make the topics, publish what's waiting, and delete what nobody uses."""
        topics, cleaned = False, 0.0
        loop = asyncio.get_running_loop()
        while True:
            try:
                if not topics:
                    await asyncio.to_thread(broker.ensure_topics)
                    topics = True
                await records.publish_waiting(pool, broker)
                if loop.time() - cleaned >= CLEAN_EVERY or not cleaned:
                    await records.delete_unused(pool, settings.HUB_KEEP_DAYS)
                    cleaned = loop.time()
            except Exception as error:
                logger.warning("Background work failed, will try again: %s", type(error).__name__)
                topics = False
            await asyncio.sleep(PUBLISH_EVERY)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.pool = pool = await connect(settings.HUB_DATABASE_URL)
        task, listener = None, None
        try:
            if not settings.HUB_KAFKA_KEEPS:
                await records.requeue(pool)
            if background:
                task = asyncio.create_task(keep_going(pool))
            if settings.HUB_MLLP_PORT:
                listener = framing.listen(mllp.handler(pool, broker, settings), settings.HUB_MLLP_PORT)
                app.state.mllp_port = await listener.__aenter__()
            yield
        finally:
            if listener:
                await listener.__aexit__(None, None, None)
            if task:
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
            await pool.close()

    app = FastAPI(title="CarePath data hub", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(Guard, key=settings.HUB_APP_KEY, max_body=6 * settings.HUB_MAX_FILE_BYTES + 4096)  # JSON can spell a byte with six

    @app.middleware("http")
    async def no_store(request: Request, call_next):
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.exception_handler(RequestValidationError)
    async def invalid(request: Request, error: RequestValidationError):
        fields = sorted({str(part) for problem in error.errors() for part in problem["loc"][1:2]})
        return JSONResponse({"detail": f"The request isn't right: {', '.join(fields)[:100] or 'body'}"}, 422)

    @app.exception_handler(StarletteHTTPException)
    async def refused(request: Request, error: StarletteHTTPException):
        return JSONResponse({"detail": error.detail}, error.status_code)

    @app.exception_handler(intake.IntakeError)
    async def not_taken(request: Request, error: intake.IntakeError):
        return JSONResponse({"detail": str(error)}, error.status)

    async def ready_parts(pool: asyncpg.Pool) -> Dict[str, bool]:
        async def database() -> bool:
            try:
                return await asyncio.wait_for(pool.fetchval("SELECT true"), 3)
            except Exception:
                return False

        async def airflow() -> bool:
            if not settings.HUB_AIRFLOW_URL:
                return False
            base = settings.HUB_AIRFLOW_URL.rstrip("/")
            try:
                async with httpx.AsyncClient(timeout=2) as client:
                    for path in ("/api/v2/monitor/health", "/health"):  # Airflow 3, then 2
                        if (await client.get(base + path)).status_code == 200:
                            return True
            except httpx.HTTPError:
                pass
            return False

        found = await asyncio.gather(database(), look(broker.ready), airflow())
        return dict(zip(("database", "kafka", "airflow"), map(bool, found)))

    async def ready_now(pool: asyncpg.Pool) -> Dict[str, bool]:
        return await cached("ready", lambda: ready_parts(pool))

    @app.get("/api/health")
    async def health():
        return {"status": "ok", "service": "carepath-hub"}

    @app.get("/api/ready")
    async def ready(request: Request):
        return await ready_now(request.app.state.pool)

    async def accept(request: Request, kind: str, name: str, origin: str, text: str) -> JSONResponse:
        pool, who = request.app.state.pool, Who(request)
        if len(text.encode("utf-8", "replace")) > settings.HUB_MAX_FILE_BYTES:
            raise HTTPException(413, f"A file can be at most {settings.HUB_MAX_FILE_BYTES:,} bytes")
        pieces = intake.split(kind, text, settings.HUB_MAX_RECORDS_PER_FILE, 3 * settings.HUB_MAX_FILE_BYTES)
        name = "".join(c for c in name if c.isprintable() and c != "\ufffd")[:200] or "file"
        stored = await records.locked(pool, who.workspace, lambda connection: records.add_file(
            connection, who.workspace, kind, name, origin, text, pieces, "hub", settings.HUB_MAX_RECORDS_PER_WORKSPACE))
        try:
            await records.publish(pool, broker, stored["records"])
        except Exception as error:  # What's stored is published later
            logger.warning("Publishing failed, will try again: %s", type(error).__name__)
        return JSONResponse(stored, 202)

    @app.post("/v1/files")
    async def add_file(body: FileIn, request: Request):
        kind = body.kind or intake.detect(body.text)
        if not kind:
            raise HTTPException(422, "This isn't an HL7 message, an eligibility file or a claim")
        return await accept(request, kind, body.name, "upload", body.text)

    @app.post("/v1/samples")
    async def add_sample(body: SampleIn, request: Request):
        if body.what != "repeat":
            name, text = samples.sample(body.kind, body.what)
            return await accept(request, body.kind, name, "sample", text)
        name = samples.name_of(body.kind, "good")
        raws = await request.app.state.pool.fetch(
            "SELECT raw FROM hub.records WHERE file_id = (SELECT id FROM hub.files WHERE workspace = $1 AND kind = $2 "
            "AND origin = 'sample' AND name = $3 ORDER BY received_at DESC LIMIT 1) ORDER BY line", Who(request).workspace, body.kind, name)
        if not raws:
            raise HTTPException(422, "Send a good sample first")
        return await accept(request, body.kind, name, "sample", samples.joined(body.kind, [row["raw"] for row in raws]))

    @app.get("/v1/samples/{kind}/{what}")
    async def get_sample(kind: Kind, what: Literal["good", "mistakes"]):
        name, text = samples.sample(kind, what)
        return {"name": name, "text": text}

    @app.get("/v1/overview")
    async def overview(request: Request):
        pool, workspace = request.app.state.pool, Who(request).workspace
        counts: Dict[str, Dict[str, int]] = {kind: {} for kind in intake.KINDS}
        for row in await pool.fetch("SELECT kind, status, count(*) AS n FROM hub.records WHERE workspace = $1 GROUP BY kind, status", workspace):
            counts[row["kind"]][row["status"]] = row["n"]

        async def topic(kind: str, name: str) -> Dict[str, Any]:
            try:
                messages, waiting = await look(broker.size, name, f"hub-{kind}")
            except Exception:
                messages = waiting = 0
            return {"name": name, "kind": kind, "messages": messages, "waiting": waiting}

        parts = await ready_now(pool)

        async def sizes() -> list:
            return [await topic(k, n) for k, n in kafka.TOPICS.items()]

        topics = (await cached("topics", sizes) if parts["kafka"]
                  else [{"name": n, "kind": k, "messages": 0, "waiting": 0} for k, n in kafka.TOPICS.items()])
        runs = await pool.fetch("SELECT id, dag, kind, status, started_at, finished_at, counts, step FROM hub.runs "
                                "WHERE NOT (dag <> 'data_checks' AND status = 'success' AND counts = '{}') "  # One that found nothing to take
                                "ORDER BY started_at DESC LIMIT 15")
        tests = await pool.fetch(
            "WITH latest AS (SELECT run_id, round FROM hub.checks ORDER BY at DESC, round DESC LIMIT 1) "
            "SELECT c.name, c.words, c.status, c.failures, c.at, coalesce(first.failures, 0) AS found "
            "FROM hub.checks c JOIN latest USING (run_id, round) "
            "LEFT JOIN hub.checks first ON first.run_id = c.run_id AND first.name = c.name AND first.round = 1 ORDER BY c.name")
        checks = {
            "at": max((t["at"] for t in tests), default=None),
            "passed": sum(t["status"] == "pass" for t in tests), "failed": sum(t["status"] == "fail" for t in tests),
            "warned": sum(t["status"] == "warn" for t in tests),
            "tests": [{key: t[key] for key in ("name", "words", "status", "failures", "found")} for t in tests],
        }
        checks["at"] = checks["at"].isoformat() if checks["at"] else None
        return {"ready": parts, "counts": counts, "topics": topics, "runs": [_plain(run) for run in runs], "checks": checks}

    @app.get("/v1/records")
    async def list_records(
        request: Request, kind: Optional[Kind] = None, status: Optional[str] = Query(None, max_length=20),
        limit: int = Query(50, ge=1, le=200), before: Optional[str] = Query(None, max_length=40),
    ):
        pool, workspace = request.app.state.pool, Who(request).workspace
        rows = await pool.fetch(
            f"SELECT {COLUMNS} FROM hub.records r LEFT JOIN hub.files f ON f.id = r.file_id WHERE r.workspace = $1 "
            "AND ($2::text IS NULL OR r.kind = $2) AND ($3::text IS NULL OR r.status = $3) "
            "AND ($4::uuid IS NULL OR (r.received_at, r.line, r.id) < "
            "(SELECT received_at, line, id FROM hub.records WHERE id = $4 AND workspace = $1)) "
            "ORDER BY r.received_at DESC, r.line DESC, r.id DESC LIMIT $5",
            workspace, kind, status, _id(before) if before else None, limit + 1)
        return {"records": [_plain(row) for row in rows[:limit]], "more": len(rows) > limit}

    @app.get("/v1/records/{id}")
    async def get_record(id: str, request: Request):
        pool, workspace, record_id = request.app.state.pool, Who(request).workspace, _id(id)
        row = await pool.fetchrow(
            f"SELECT {COLUMNS}, r.raw, r.parsed, r.resources FROM hub.records r LEFT JOIN hub.files f ON f.id = r.file_id "
            "WHERE r.id = $1 AND r.workspace = $2", record_id, workspace)
        if not row:
            raise HTTPException(404, "There is no such record")
        events = await pool.fetch("SELECT at, what, who, detail FROM hub.events WHERE record_id = $1 ORDER BY id", record_id)
        attempts = await pool.fetch(
            "WITH RECURSIVE up AS (SELECT id, replay_of FROM hub.records WHERE id = $1 "
            "UNION SELECT r.id, r.replay_of FROM hub.records r JOIN up ON r.id = up.replay_of), "
            "down AS (SELECT id FROM up UNION SELECT r.id FROM hub.records r JOIN down ON r.replay_of = down.id) "
            "SELECT id, attempt, status, received_at FROM hub.records WHERE id IN (SELECT id FROM down) AND workspace = $2 "
            "ORDER BY attempt, received_at", record_id, workspace)
        return {**_plain(row), "events": [_plain(e) for e in events], "attempts": [_plain(a) for a in attempts]}

    async def not_rejected(pool: asyncpg.Pool, record_id: uuid.UUID, workspace: str) -> HTTPException:
        there = await pool.fetchval("SELECT EXISTS (SELECT 1 FROM hub.records WHERE id = $1 AND workspace = $2)", record_id, workspace)
        return HTTPException(409, "This record isn't rejected any more") if there else HTTPException(404, "There is no such record")

    @app.post("/v1/records/{id}/replay")
    async def replay(id: str, body: Replay, request: Request):
        pool, who, record_id = request.app.state.pool, Who(request), _id(id)
        raw = intake.clean(body.raw).strip("\ufeff\r\n\x0b\x1c")
        if not raw.strip():
            raise HTTPException(422, "There is no text to send")
        if len(raw.encode()) > settings.HUB_MAX_FILE_BYTES or len(raw) > intake.MAX_RECORD_CHARS:
            raise HTTPException(413, "That's too large")
        new = uuid.uuid4()

        async def again(connection: asyncpg.Connection) -> bool:
            old = await connection.fetchrow(
                "UPDATE hub.records SET status = 'replayed', updated_at = now() WHERE id = $1 AND workspace = $2 AND status = 'rejected' "
                "RETURNING kind, file_id, line, attempt", record_id, who.workspace)
            if old:
                name = await connection.fetchval("SELECT name FROM hub.files WHERE id = $1", old["file_id"]) or "replay"
                file_id = uuid.uuid4()
                await connection.execute(
                    "INSERT INTO hub.files (id, workspace, kind, name, origin, size, sha256) VALUES ($1, $2, $3, $4, 'replay', $5, "
                    "encode(sha256(convert_to($6, 'UTF8')), 'hex'))", file_id, who.workspace, old["kind"], name, len(raw.encode()), raw)
                await connection.execute(
                    "INSERT INTO hub.records (id, workspace, kind, file_id, line, raw, status, attempt, replay_of, topic) "
                    "VALUES ($1, $2, $3, $4, $5, $6, 'received', $7, $8, $9)", new, who.workspace, old["kind"], file_id, old["line"],
                    raw, old["attempt"] + 1, record_id, kafka.TOPICS[old["kind"]])
                await connection.execute("UPDATE hub.records SET replaced_by = $2 WHERE id = $1", record_id, new)
                await event(connection, record_id, "replayed", who.name, {"replaced_by": str(new)})
                await event(connection, new, "edited", who.name, {"replay_of": str(record_id)})
                await event(connection, new, "received", who.name)
                await records.trim(connection, who.workspace, settings.HUB_MAX_RECORDS_PER_WORKSPACE)
            return bool(old)

        old = await records.locked(pool, who.workspace, again)
        if not old:
            raise await not_rejected(pool, record_id, who.workspace)
        try:
            await records.publish(pool, broker, [new])
        except Exception as error:
            logger.warning("Publishing failed, will try again: %s", type(error).__name__)
        return JSONResponse({"id": str(new)}, 202)

    @app.post("/v1/records/{id}/dismiss")
    async def dismiss(id: str, request: Request, body: Optional[Dismiss] = None):
        pool, who, record_id = request.app.state.pool, Who(request), _id(id)
        note = intake.clean(body.note) if body else ""
        async with pool.acquire() as connection, connection.transaction():
            changed = await connection.fetchval(
                "UPDATE hub.records SET status = 'dismissed', updated_at = now() WHERE id = $1 AND workspace = $2 AND status = 'rejected' "
                "RETURNING id", record_id, who.workspace)
            if changed:
                await event(connection, record_id, "dismissed", who.name, {"note": note} if note else None)
        if not changed:
            raise await not_rejected(pool, record_id, who.workspace)
        return {"id": str(record_id)}

    @app.get("/v1/topics/{name}/messages")
    async def messages(name: str, request: Request, limit: int = Query(10, ge=1, le=50)):
        if name not in kafka.TOPICS.values():
            raise HTTPException(404, "There is no such topic")
        workspace = Who(request).workspace
        try:
            found = await look(broker.newest, name, limit, f"{workspace}:")
        except Exception:
            raise HTTPException(503, "Kafka can't be reached") from None
        shown = []
        for message in found:
            try:
                value = json.loads(message.value)
                shown.append({"partition": message.partition, "offset": message.offset, "at": message.at.isoformat(),
                              "key": message.key, "record_id": str(value["record_id"]), "raw": str(value["raw"])})
            except (ValueError, KeyError, TypeError):
                continue
        return {"messages": shown}

    return app


def __getattr__(name: str) -> Any:
    """`app` is made when a server asks for it, so that importing this module needs no settings."""
    if name == "app":
        configure_logging("INFO")
        logging.getLogger("httpx").setLevel(logging.WARNING)
        globals()["app"] = create_app()
        return globals()["app"]
    raise AttributeError(name)
