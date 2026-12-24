"""
OpenTelemetry traces: one for each request, with the steps of a chat question inside it.

Off unless TRACES says where they go: "console" (one line for each step, for a computer) or "gcp" (Google Cloud Trace, for Cloud Run).
We write every span and attribute ourselves instead of letting a library do it, because addresses and queries can name a patient: a
request is called by its route, such as "GET /api/patients/{mrn}", and attributes go through the same scrubbing as the log.
"""
import json
import logging
import time
from contextlib import contextmanager
from typing import Any, Dict, Iterator, List, Optional, Sequence

import httpx
from opentelemetry import trace
from opentelemetry.propagate import extract
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import ReadableSpan, TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor, SimpleSpanProcessor, SpanExporter, SpanExportResult
from opentelemetry.sdk.trace.sampling import ALWAYS_ON
from opentelemetry.trace import Span, SpanKind, Status, StatusCode

from carepath_common.log_privacy import scrub
from carepath_common.settings import AppSettings

logger = logging.getLogger(__name__)

METADATA = "http://metadata.google.internal/computeMetadata/v1"


class Settings(AppSettings):
    TRACES: str = ""  # "", "console" or "gcp"


settings = Settings()
_provider: Optional[TracerProvider] = None  # None: every span below does nothing


def set_up(service: str, exporter: Optional[SpanExporter] = None) -> None:
    """Start sending traces, if TRACES says so. An `exporter` of a test is used at once."""
    global _provider
    if exporter:
        processor = SimpleSpanProcessor(exporter)
    elif settings.TRACES == "console":
        processor = SimpleSpanProcessor(Console())
    elif settings.TRACES == "gcp":
        processor = BatchSpanProcessor(CloudTrace())  # In the background. A trace that can't be sent is lost, and nobody waits for it
    elif settings.TRACES:
        raise ValueError('TRACES must be empty, "console" or "gcp"')
    else:
        return
    shut_down()
    # Every request, also when Google didn't choose it for its own sample: we have few
    _provider = TracerProvider(resource=Resource({"service.name": service}), sampler=ALWAYS_ON)
    _provider.add_span_processor(processor)


def shut_down() -> None:
    """Send what is left."""
    global _provider
    if _provider:
        _provider.shutdown()
        _provider = None


@contextmanager
def span(name: str, kind: SpanKind = SpanKind.INTERNAL, context: Any = None, **attributes: Any) -> Iterator[Span]:
    """A step. An exception marks it as failed, with the exception's type and never its text."""
    if not _provider:
        yield trace.INVALID_SPAN
        return
    with _provider.get_tracer("carepath").start_as_current_span(
            name, context=context, kind=kind, record_exception=False, set_status_on_exception=False) as current:
        note(current, **attributes)
        try:
            yield current
        except BaseException as error:
            current.set_status(Status(StatusCode.ERROR, type(error).__name__))
            raise


def note(current: Span, **attributes: Any) -> None:
    """Add facts to a step. What could identify a patient is hidden, and None is left out."""
    for name, value in scrub(attributes).items():
        if value is not None:
            current.set_attribute(f"carepath.{name}", value if isinstance(value, (str, bool, int, float)) else str(value))


def _route(scope: Dict[str, Any]) -> Optional[str]:
    """The path as the code has it, with "{mrn}" and not the number. FastAPI keeps a router's prefix apart."""
    whole = scope.get("fastapi", {}).get("effective_route_context")
    return getattr(whole, "path_format", None) or getattr(scope.get("route"), "path", None)


class Traced:
    """ASGI middleware: a span for each request to the API, called by its route."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if not _provider or scope["type"] != "http" or not scope["path"].startswith("/api/") or scope["path"] == "/api/health":
            return await self.app(scope, receive, send)
        headers = {key.decode("latin-1").lower(): value.decode("latin-1") for key, value in scope["headers"]}
        # Google's own trace of the request, so that its request log and these steps are found together
        context = extract({"traceparent": headers["traceparent"]}) if "traceparent" in headers else None
        with span(scope["method"], SpanKind.SERVER, context) as current:
            async def sending(message):
                if message["type"] == "http.response.start":
                    current.set_attribute("http.response.status_code", message["status"])
                    if message["status"] >= 500:
                        current.set_status(Status(StatusCode.ERROR))
                await send(message)
            try:
                await self.app(scope, receive, sending)
            finally:
                route = _route(scope)  # Known only once the app has found it
                current.update_name(f"{scope['method']} {route or 'other'}")
                current.set_attribute("http.request.method", scope["method"])
                if route:
                    current.set_attribute("http.route", route)


class Console(SpanExporter):
    def export(self, spans: Sequence[ReadableSpan]) -> SpanExportResult:
        for done in spans:
            took = (done.end_time - done.start_time) / 1e6
            print(f"trace {done.context.trace_id:032x} {took:8.1f} ms  {done.name} {json.dumps(dict(done.attributes))}", flush=True)
        return SpanExportResult.SUCCESS


def _time(nanoseconds: int) -> str:
    seconds, rest = divmod(nanoseconds, 10 ** 9)
    return f"{time.strftime('%Y-%m-%dT%H:%M:%S', time.gmtime(seconds))}.{rest:09d}Z"


def _value(value: Any) -> Dict[str, Any]:
    if isinstance(value, bool):
        return {"boolValue": value}
    if isinstance(value, int):
        return {"intValue": str(value)}
    return {"stringValue": {"value": str(value)[:256]}}


class CloudTrace(SpanExporter):
    """Google Cloud Trace over plain HTTPS. Google's own library would bring gRPC along, which needs a lot of our 512 MiB."""

    def __init__(self, client: Optional[httpx.Client] = None):
        self._client = client or httpx.Client(timeout=10)
        self._project = ""
        self._token, self._until = "", 0.0

    def _metadata(self, path: str) -> httpx.Response:
        return self._client.get(f"{METADATA}/{path}", headers={"Metadata-Flavor": "Google"}).raise_for_status()

    def _access(self) -> str:
        if time.monotonic() > self._until:
            found = self._metadata("instance/service-accounts/default/token").json()
            self._token, self._until = found["access_token"], time.monotonic() + found["expires_in"] - 120
        return self._token

    def _shown(self, done: ReadableSpan) -> Dict[str, Any]:
        id = f"{done.context.span_id:016x}"
        attributes = {"service.name": done.resource.attributes["service.name"], **done.attributes}
        return {
            "name": f"projects/{self._project}/traces/{done.context.trace_id:032x}/spans/{id}", "spanId": id,
            "displayName": {"value": done.name[:128]}, "startTime": _time(done.start_time), "endTime": _time(done.end_time),
            **({"parentSpanId": f"{done.parent.span_id:016x}"} if done.parent else {}),
            "spanKind": "SERVER" if done.kind == SpanKind.SERVER else "CLIENT" if done.kind == SpanKind.CLIENT else "INTERNAL",
            "attributes": {"attributeMap": {name: _value(value) for name, value in attributes.items()}},
            **({"status": {"code": 2, "message": done.status.description or ""}} if done.status.status_code == StatusCode.ERROR else {}),
        }

    def export(self, spans: Sequence[ReadableSpan]) -> SpanExportResult:
        try:
            self._project = self._project or self._metadata("project/project-id").text
            shown: List[Dict[str, Any]] = [self._shown(done) for done in spans]
            self._client.post(f"https://cloudtrace.googleapis.com/v2/projects/{self._project}/traces:batchWrite", json={"spans": shown},
                              headers={"Authorization": f"Bearer {self._access()}"}).raise_for_status()
        except (httpx.HTTPError, KeyError, ValueError) as error:
            status = getattr(getattr(error, "response", None), "status_code", "")
            logger.warning("Traces could not be sent: %s %s", type(error).__name__, status)
            return SpanExportResult.FAILURE
        return SpanExportResult.SUCCESS

    def shutdown(self) -> None:
        self._client.close()
