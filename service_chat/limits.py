"""Limits on /triage, which has no sign-in. Counts are kept per process."""
import time
from collections import deque
from typing import Deque, Dict

from fastapi import HTTPException, Request

from service_chat.config import settings


class RateLimiter:
    """Sliding-window limits per client per minute, and in total per day. 0 turns a limit off."""

    def __init__(self) -> None:
        self._by_client: Dict[str, Deque[float]] = {}
        self._today: Deque[float] = deque()

    def check(self, client: str, per_minute: int, per_day: int) -> None:
        """Count a request, or answer 429 if it's over a limit."""
        now = time.monotonic()
        while self._today and self._today[0] <= now - 86400:
            self._today.popleft()
        self._by_client = {c: t for c, t in self._by_client.items() if t[-1] > now - 60}

        recent = self._by_client.get(client, deque())
        while recent and recent[0] <= now - 60:
            recent.popleft()

        if per_minute and len(recent) >= per_minute:
            raise HTTPException(429, "Too many questions. Please wait a minute and try again.")
        if per_day and len(self._today) >= per_day:
            raise HTTPException(429, "This demo has reached its daily limit. Please try again tomorrow.")

        if per_minute:
            recent.append(now)
            self._by_client[client] = recent
        if per_day:
            self._today.append(now)


def _client_address(request: Request) -> str:
    if settings.TRUST_X_FORWARDED_FOR:
        # The host's proxy appends the real address last. Callers can fake the earlier ones.
        forwarded = request.headers.get("x-forwarded-for", "")
        if forwarded:
            return forwarded.split(",")[-1].strip()
    return request.client.host if request.client else "unknown"


def limit_triage(request: Request) -> None:
    """FastAPI dependency: apply the configured limits."""
    request.app.state.rate_limiter.check(
        _client_address(request), settings.TRIAGE_MAX_PER_MINUTE, settings.TRIAGE_MAX_PER_DAY
    )
