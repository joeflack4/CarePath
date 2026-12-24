"""Traces show the steps of a request, and nothing about whom it was for."""
import json

import httpx
import pytest
from opentelemetry.sdk.trace.export import SpanExportResult
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from carepath_common import telemetry

QUESTION = "What was my last hemoglobin, and is it low?"


@pytest.fixture
def spans(combined_client):
    exporter = InMemorySpanExporter()
    telemetry.set_up("test", exporter)
    yield exporter
    telemetry.shut_down()


def test_the_steps_of_a_question_are_one_trace(combined_client, spans):
    answer = combined_client.post("/api/triage", json={"patient_mrn": "MRN1001", "query": QUESTION}).json()
    found = {span.name: span for span in spans.get_finished_spans()}
    assert set(found) == {"POST /api/triage", "chat: read the record", "chat: check the question", "chat: answer", "chat: save"}
    request = found.pop("POST /api/triage")
    assert all(step.parent.span_id == request.context.span_id for step in found.values())
    assert request.attributes["http.response.status_code"] == 200
    assert request.attributes["carepath.trace_id"] == answer["trace_id"]  # Leads from the chat's Details to the trace
    assert found["chat: answer"].attributes["carepath.mode"] == "mock"


def test_a_trace_names_no_patient_and_no_question(combined_client, spans):
    combined_client.post("/api/triage", json={"patient_mrn": "MRN1001", "query": QUESTION})
    combined_client.get("/api/patients/MRN1001/summary?mrn=MRN1001")
    combined_client.get("/api/patients/MRN9999")
    combined_client.get("/api/nothing/MRN1001")
    seen = " ".join(f"{s.name} {dict(s.attributes)} {s.status.description}" for s in spans.get_finished_spans())
    assert "/api/patients/{mrn}" in seen
    assert not any(private in seen for private in ("MRN1001", "MRN9999", "hemoglobin", "Rivera"))


def test_health_checks_and_the_page_leave_no_trace(combined_client, spans):
    combined_client.get("/api/health")
    combined_client.get("/")
    assert spans.get_finished_spans() == ()


def test_it_joins_googles_trace_even_when_google_did_not_choose_it(combined_client, spans):
    trace_id = "0af7651916cd43dd8448eb211c80319c"
    combined_client.get("/api/patients", headers={"traceparent": f"00-{trace_id}-b7ad6b7169203331-00"})
    assert f"{spans.get_finished_spans()[0].context.trace_id:032x}" == trace_id


def test_an_error_leaves_its_type_and_not_its_text(spans):
    with pytest.raises(ValueError):
        with telemetry.span("step"):
            raise ValueError("Mateo Rivera is not known")
    [step] = spans.get_finished_spans()
    assert step.status.description == "ValueError" and not step.events


def test_off_unless_set(combined_client, monkeypatch):
    assert telemetry._provider is None
    with telemetry.span("step", mode="mock") as step:
        telemetry.note(step, more=1)
    monkeypatch.setattr(telemetry.settings, "TRACES", "elsewhere")
    with pytest.raises(ValueError):
        telemetry.set_up("test")


def _google(status=200):
    sent = []

    def answer(request):
        sent.append(request)
        if request.url.host == "metadata.google.internal":
            return httpx.Response(200, text="demo") if request.url.path.endswith("project-id") \
                else httpx.Response(200, json={"access_token": "abc", "expires_in": 3600})
        return httpx.Response(status, json={})
    return telemetry.CloudTrace(httpx.Client(transport=httpx.MockTransport(answer))), sent


def test_what_google_gets(spans):
    with telemetry.span("outer", mode="mock", tokens_in=12, cost_usd=0.00006):
        with telemetry.span("inner"):
            pass
    google, sent = _google()
    assert google.export(spans.get_finished_spans()) == SpanExportResult.SUCCESS
    assert sent[-1].url == "https://cloudtrace.googleapis.com/v2/projects/demo/traces:batchWrite"
    inner, outer = json.loads(sent[-1].content)["spans"]
    assert inner["parentSpanId"] == outer["spanId"] and outer["name"].endswith(f"/spans/{outer['spanId']}")
    assert outer["startTime"] < outer["endTime"] and outer["endTime"].endswith("Z")
    assert outer["attributes"]["attributeMap"]["carepath.tokens_in"] == {"intValue": "12"}
    assert outer["attributes"]["attributeMap"]["carepath.cost_usd"] == {"stringValue": {"value": "6e-05"}}


def test_a_refusal_by_google_is_only_a_warning(spans, caplog):
    with telemetry.span("step"):
        pass
    google, _ = _google(403)
    assert google.export(spans.get_finished_spans()) == SpanExportResult.FAILURE
    assert "HTTPStatusError 403" in caplog.text and "abc" not in caplog.text
