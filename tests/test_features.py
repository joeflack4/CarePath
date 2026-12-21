"""A feature is served, started and stopped in both deployment shapes."""
from contextlib import asynccontextmanager

import pytest
from fastapi import APIRouter, Depends, Request
from fastapi.testclient import TestClient

import service_combined.app
import service_db_api.app
from features import auth
from features.base import Feature
from service_combined.config import settings as combined_settings
from service_db_api.db.base import get_store
from tests.conftest import sign_in


@pytest.mark.parametrize("module, prefix", [(service_db_api.app, ""), (service_combined.app, "/api")])
def test_feature(module, prefix, monkeypatch, tmp_path):
    events = []
    router = APIRouter()

    @router.get("/items")
    async def items(request: Request, store=Depends(get_store)):
        await store.insert("example_items", {"name": "a"})
        return {"state": request.app.state.example, "count": await store.count("example_items")}

    @asynccontextmanager
    async def lifespan(app):
        events.append("start")
        app.state.example = "ready"
        yield
        events.append("stop")

    monkeypatch.setattr(module, "FEATURES", (auth.feature, Feature("example", router, lifespan)))
    monkeypatch.setattr(combined_settings, "FRONTEND_DIST", str(tmp_path))
    with TestClient(module.create_app()) as client:
        assert client.get(f"{prefix}/example/items").status_code == 401  # Protected without doing anything
        sign_in(client, prefix=prefix)
        assert client.get(f"{prefix}/example/items").json() == {"state": "ready", "count": 1}
        assert events == ["start"]
    assert events == ["start", "stop"]
