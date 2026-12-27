"""The visitor's cookie is Secure wherever visitors use HTTPS, also behind a load balancer that hides it."""
import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from features import visitors
from features.addresses import settings as address_settings


@pytest.mark.parametrize("app_url, headers, secure", [
    ("https://app.example.com", {"x-forwarded-proto": "http"}, True), ("", {"x-forwarded-proto": "https"}, True),
    ("", {}, False), ("http://app.example.com", {}, False)])
def test_the_cookie(monkeypatch, app_url, headers, secure):
    monkeypatch.setattr(address_settings, "APP_URL", app_url)
    app = FastAPI()

    @app.get("/")
    def who(id: str = Depends(visitors.visitor)):
        return id

    cookie = TestClient(app).get("/", headers=headers).headers["set-cookie"]
    assert cookie.startswith(visitors.VISITOR_COOKIE) and ("Secure" in cookie) is secure
