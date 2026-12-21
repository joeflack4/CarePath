"""Limits on /triage, which has no sign-in."""
from fastapi import Request

from carepath_common.limits import client_address
from service_chat.config import settings


def limit_triage(request: Request) -> None:
    """FastAPI dependency: apply the configured limits."""
    request.app.state.rate_limiter.check(
        client_address(request, settings.TRUST_X_FORWARDED_FOR),
        settings.TRIAGE_MAX_PER_MINUTE,
        settings.TRIAGE_MAX_PER_DAY,
    )
