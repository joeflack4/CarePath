"""What identifies a patient, and what they typed, stays out of the logs."""
import io
import logging

import pytest

from carepath_common.log_privacy import HIDDEN, PrivateFormatter, clean, scrub
from carepath_common.web import LOG_FORMAT
from tests.conftest import sign_in


@pytest.mark.parametrize("text, kept", [
    ('127.0.0.1:1 - "GET /api/patients/MRN1001/summary HTTP/1.1" 200', "/summary"),
    ('"GET /api/fhir/Patient/some-other-id HTTP/1.1" 200', "/api/fhir/Patient/"),
    ('"GET /api/chat-logs?patient_mrn=X-77&skip=0 HTTP/1.1" 200', "&skip=0"),
    ("Could not read P000123 at the clinic", "at the clinic"),
    ("Write to mateo.rivera@example.org or call (555) 123-4567 now", " now"),
    ("DOB: 2019-03-14, seen 2026-12-22", "seen 2026-12-22"),
])
def test_a_line_loses_what_identifies_a_patient(text, kept):
    line = clean(text)
    assert HIDDEN in line and kept in line
    assert not any(private in line for private in ("1001", "some-other-id", "X-77", "P000123", "rivera", "4567", "2019"))


@pytest.mark.parametrize("text", [
    "2026-12-22 10:00:00,123 - app - INFO - deepseek-ai/DeepSeek-V4.1-Flash-1214:fireworks-ai answered in 1.2s, cost=0.0000612",
    "Agent case 5b1f0c1e-0000-4123-8456-1234567890ab: finished after 7 steps",
    '"GET /api/health HTTP/1.1" 200',
])
def test_an_ordinary_line_stays_as_it_is(text):
    assert clean(text) == text


def test_private_fields_are_left_out_at_any_depth():
    assert scrub({"patient_mrn": "Z9", "elapsed_ms": 3.5, "mrn": None, "steps": [{"query": "Am I ill?", "path": "/patients/Z9/labs"}]}) == {
        "patient_mrn": HIDDEN, "elapsed_ms": 3.5, "mrn": None, "steps": [{"query": HIDDEN, "path": f"/patients/{HIDDEN}/labs"}]}


@pytest.fixture
def log():
    """Everything the app logs, as a deployed copy writes it."""
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(PrivateFormatter(LOG_FORMAT))
    root, level = logging.getLogger(), logging.getLogger().level
    root.addHandler(handler)
    root.setLevel(logging.INFO)
    yield stream
    root.removeHandler(handler)
    root.setLevel(level)


def test_a_question_leaves_no_trace_of_the_patient_or_the_words(log, combined_client):
    sign_in(combined_client, "MRN1001", "/api")
    answer = combined_client.post("/api/triage", json={"query": "Is my zebra-striped potassium fine?"})
    assert answer.status_code == 200
    assert combined_client.get("/api/patient-record/patients/MRN1001").status_code == 200
    written = log.getvalue()
    assert "request_completed" in written and answer.json()["trace_id"] in written
    assert not any(private in written for private in ("MRN1001", "zebra", "Rivera", "Mateo", "2019-03-14"))
