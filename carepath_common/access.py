"""Who is asking, and what they may see. Every route of every deployment uses these rules. See docs/design-access.md.

An app sets two things in its state:
  find_user      an async function from a session id to a User, or None
  service_token  what CarePath's own chat service sends, or None if this app doesn't accept one
"""
import hmac
from dataclasses import dataclass
from typing import Literal, Optional

from fastapi import Depends, HTTPException, Request

SESSION_COOKIE = "carepath_session"
SERVICE_HEADER = "X-Service-Token"
MIN_SERVICE_TOKEN = 24  # Characters


@dataclass(frozen=True)
class User:
    role: Literal["patient", "admin", "service"]
    mrn: Optional[str] = None  # Only a patient has one

    def may_see(self, mrn: Optional[str]) -> bool:
        return self.role in ("admin", "service") or (self.mrn is not None and self.mrn == mrn)


def session_id(request: Request) -> str:
    """The session id the caller sent: a header if the page is at another address than the API, else the cookie."""
    kind, _, value = request.headers.get("authorization", "").partition(" ")
    return value.strip() if kind.lower() == "bearer" else request.cookies.get(SESSION_COOKIE, "")


async def current_user(request: Request) -> Optional[User]:
    sent = request.headers.get(SERVICE_HEADER)
    if sent is not None:
        expected = request.app.state.service_token
        return User("service") if expected and hmac.compare_digest(sent.encode(), expected.encode()) else None
    id = session_id(request)
    return await request.app.state.find_user(id) if id else None


async def require_user(user: Optional[User] = Depends(current_user)) -> User:
    """FastAPI dependency: whoever is signed in. Answers 401 if nobody is."""
    if not user:
        raise HTTPException(status_code=401, detail="Please sign in")
    return user


async def require_admin(user: User = Depends(require_user)) -> User:
    if user.role != "admin":
        raise HTTPException(status_code=403, detail="Only the admin can do this")
    return user


async def require_service(user: User = Depends(require_user)) -> User:
    """Only CarePath's own chat service."""
    if user.role != "service":
        raise HTTPException(status_code=403, detail="Only CarePath's own services can do this")
    return user


def check_patient(user: User, mrn: Optional[str]) -> None:
    """Answer 403 unless the user may see this patient. Call it before looking anything up: the answer must be the
    same whether or not the patient exists."""
    if not user.may_see(mrn):
        raise HTTPException(status_code=403, detail="You can only see your own record")


def checked_service_token(token: str) -> str:
    """The token, or an error that keeps the service from starting without one."""
    if len(token) < MIN_SERVICE_TOKEN:
        raise RuntimeError(
            f"SERVICE_TOKEN must be set to at least {MIN_SERVICE_TOKEN} random characters, the same for the chat service "
            "and the DB API. Without it the DB API can't tell the chat service from anyone else."
        )
    return token
