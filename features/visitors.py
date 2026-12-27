"""Whose things these are. Anyone can be the admin, so each browser gets a random id of its own, and sees only its own."""
import hashlib
import secrets

from fastapi import Request, Response

from carepath_common.access import session_id
from features.addresses import settings as address_settings

VISITOR_COOKIE = "carepath_visitor"
VISITOR_SECONDS = 30 * 86400


def visitor(request: Request, response: Response) -> str:
    """
    FastAPI dependency: this browser's id, as a hash. It stays the same when the visitor signs in as someone else.

    A page at another address can't keep the cookie. There the session decides.
    """
    if request.headers.get("authorization"):
        return hashlib.sha256(session_id(request).encode()).hexdigest()
    id = request.cookies.get(VISITOR_COOKIE) or secrets.token_urlsafe(24)
    # As the session cookie (features/auth): behind a load balancer that hides HTTPS, APP_URL says it
    secure = "https" in (request.url.scheme, request.headers.get("x-forwarded-proto")) \
        or address_settings.APP_URL.startswith("https://")
    response.set_cookie(VISITOR_COOKIE, id, max_age=VISITOR_SECONDS, path="/", httponly=True, samesite="lax", secure=secure)
    return hashlib.sha256(id.encode()).hexdigest()
