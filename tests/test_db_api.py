"""DB API endpoints."""
import os

import pytest

from carepath_common.conversations import MAX_TURNS


@pytest.mark.parametrize("path, record_id", [
    ("/patients", "P000123"),
    ("/encounters", "ENC-2024-09-15-01"),
    ("/claims", "CLM-2024-0001"),
    ("/documents", "DOC-CAREPLAN-P000123-2024"),
    ("/chat-logs", "CONV-2024-09-15-P000123-01"),
])
def test_list_get_and_not_found(db_client, path, record_id):
    page = db_client.get(path).json()
    # The features add the synthetic children's visits after CarePath's own encounter
    assert (page["skip"], page["limit"]) == (0, 10)
    assert (page["total"] > 1) == (path == "/encounters")
    assert db_client.get(f"{path}?skip={page['total']}").json()["items"] == []
    assert db_client.get(f"{path}/{record_id}").json() == page["items"][0]
    missing = db_client.get(f"{path}/nope")
    assert missing.status_code == 404
    assert missing.json()["detail"].endswith("nope not found")


def test_filters(db_client):
    assert db_client.get("/documents?source_type=care_plan&patient_mrn=P000123").json()["total"] == 1
    assert db_client.get("/documents?source_type=other").json()["total"] == 0
    assert db_client.get("/patients/P000123/documents").json()["count"] == 1
    assert db_client.get("/patients/P000123/encounters").json()["count"] == 1


def test_patient_summary(db_client):
    summary = db_client.get("/patients/P000123/summary").json()
    assert summary["summary_metadata"] == {
        "mrn": "P000123", "encounter_count": 1, "claim_count": 1, "document_count": 1
    }
    assert db_client.get("/patients/nope/summary").status_code == 404


def test_only_the_chat_service_creates_chat_logs(db_client):
    body = {"patient_mrn": "P000123", "asked_by": "patient", "messages": [{"role": "user", "content": "Hi"}]}
    assert db_client.post("/chat-logs", json=body).status_code == 403  # Not even the admin
    service = {"X-Service-Token": os.environ["SERVICE_TOKEN"]}
    created = db_client.post("/chat-logs", json=body, headers=service)
    assert created.status_code == 201
    log = created.json()
    assert db_client.get(f"/chat-logs/{log['conversation_id']}").json() == {**log, "turns_left": MAX_TURNS - 1}
    assert db_client.get("/chat-logs").json()["items"][0]["conversation_id"] == log["conversation_id"]  # Last used first
    assert db_client.post("/chat-logs", json={**body, "messages": []}, headers=service).status_code == 400


def test_health(db_client):
    assert db_client.get("/health").json()["status"] == "ok"
    assert db_client.get("/health/db").json()["connected"] is True
