"""Limits on /triage: per minute and per day here, and per account in features/limits."""
from typing import Any, Dict, Optional

from fastapi import HTTPException, Request

from carepath_common.access import User
from carepath_common.limits import client_address
from service_chat.config import settings

EMERGENCY = "In an emergency, call 911."


def limit_triage(request: Request) -> None:
    """FastAPI dependency: apply the configured limits."""
    request.app.state.rate_limiter.check(
        client_address(request, settings.TRUST_X_FORWARDED_FOR),
        settings.TRIAGE_MAX_PER_MINUTE,
        settings.TRIAGE_MAX_PER_DAY,
    )


def _duration(seconds: int) -> str:
    """Rounded up to minutes, such as "1 hour and 5 minutes"."""
    hours, minutes = divmod(max(1, -(-seconds // 60)), 60)
    parts = [f"{n} {word}{'s' if n > 1 else ''}" for n, word in ((hours, "hour"), (minutes, "minute")) if n]
    return " and ".join(parts)


def _words(usage: Dict[str, Any]) -> str:
    if usage["state"] == "paused":
        return ("The chat is paused for this account, because it went over the limit too many times in a row. "
                f"An admin has to review it before you can ask again. {EMERGENCY}")
    return (f"You've reached the limit of {usage['limit']} questions an hour. "
            f"You can ask again in {_duration(usage['blocked_for'])}. {EMERGENCY}")


async def count_question(request: Request, user: User) -> Optional[Dict[str, Any]]:
    """Count a question for the account. Returns where it stands, or answers 429 while it's blocked or paused."""
    # The feature itself if it runs in this app, else the DB API, which has it
    accounts = getattr(request.app.state, "chat_accounts", None) or request.app.state.data_api
    allowed, usage = await accounts.ask(user, client_address(request, settings.TRUST_X_FORWARDED_FOR))
    if not allowed:
        wait = {"Retry-After": str(usage["blocked_for"])} if usage["state"] == "blocked" else None
        raise HTTPException(429, {"error": _words(usage), "usage": usage}, headers=wait)
    return usage
