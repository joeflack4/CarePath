"""What only the single public service does."""


def test_serves_the_frontend_and_health(combined_client):
    page = combined_client.get("/")
    assert "CarePath" in page.text
    assert "frame-ancestors 'none'" in page.headers["content-security-policy"]
    assert page.headers["x-content-type-options"] == "nosniff"
    assert combined_client.get("/api/health").json()["status"] == "ok"


def test_chat_logs_cannot_be_written_from_outside(combined_client):
    body = {"patient_mrn": "P000123", "messages": [{"role": "user", "content": "Hi"}]}
    assert combined_client.post("/api/chat-logs", json=body).status_code in (404, 405)
    assert combined_client.get("/api/chat-logs").json()["total"] == 1


def test_unknown_api_paths_are_json_404s(combined_client):
    response = combined_client.get("/api/nope")
    assert response.status_code == 404
    assert response.json() == {"detail": "Not found"}


def test_no_cross_site_access_by_default(combined_client):
    response = combined_client.get("/api/patients", headers={"Origin": "https://example.com"})
    assert "access-control-allow-origin" not in response.headers
