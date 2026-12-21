"""A pediatric growth chart that reads measurements from a health record system through SMART on FHIR."""
from contextlib import asynccontextmanager

import httpx
from fastapi import APIRouter

from features.base import Feature
from features.growth_chart import mock_ehr, routes
from features.growth_chart.expiring import ExpiringDict

router = APIRouter()
router.include_router(routes.router)
router.include_router(mock_ehr.router, prefix="/ehr")


@asynccontextmanager
async def lifespan(app):
    app.state.growth_sessions = ExpiringDict(routes.SESSION_SECONDS, max_items=1000)
    app.state.mock_ehr_codes = ExpiringDict(mock_ehr.CODE_SECONDS, max_items=1000)
    app.state.mock_ehr_tokens = ExpiringDict(mock_ehr.TOKEN_SECONDS, max_items=1000)
    # Requests to the built-in server stay in this process
    own = httpx.AsyncClient(transport=httpx.ASGITransport(app=app))
    async with own, httpx.AsyncClient(timeout=10) as external:
        app.state.growth_http = {"own": own, "external": external}
        yield


feature = Feature("growth-chart", router, lifespan)
