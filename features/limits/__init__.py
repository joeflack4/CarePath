"""How many questions an account may ask the chat, and the admin's list of blocked ones. See docs/design-rate-limits.md."""
import logging
from contextlib import asynccontextmanager
from typing import Any, Dict, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field, field_validator
from pydantic_settings import BaseSettings

from carepath_common.access import User, require_admin, require_service, require_user
from carepath_common.limits import client_address
from features.base import Feature
from features.limits import policy
from features.limits.accounts import Accounts
from features.patient_record.overview import list_patients
from features.patient_record.record import PatientRecord
from service_db_api.db.base import DataStore, get_store

logger = logging.getLogger(__name__)
router = APIRouter()


class Settings(BaseSettings):
    CHAT_MAX_PER_HOUR: int = Field(20, ge=0)  # Questions, for each account at each address. 0 means no limit
    CHAT_WARN_AT: int = 10  # From this question on, the page shows how many are left
    CHAT_BLOCK_HOURS: str = "1,2,6,24"  # For the first offense, the second and so on. One more pauses the account
    TRUST_X_FORWARDED_FOR: bool = False  # Only behind a proxy that appends the real client address

    class Config:
        env_file = ".env"
        case_sensitive = True
        extra = "ignore"

    @field_validator("CHAT_BLOCK_HOURS")
    @classmethod
    def are_hours(cls, text: str) -> str:
        if not all(0 < float(hours) < 10_000 for hours in text.split(",")):
            raise ValueError("Give hours above 0, with commas between them")
        return text


settings = Settings()


def rules() -> policy.Rules:
    blocks = tuple(float(hours) * policy.HOUR for hours in settings.CHAT_BLOCK_HOURS.split(","))
    return policy.Rules(settings.CHAT_MAX_PER_HOUR, settings.CHAT_WARN_AT, blocks)


@router.get("/me")
async def my_usage(request: Request, user: User = Depends(require_user)):
    """Where the caller stands. Doesn't count as a question."""
    address = client_address(request, settings.TRUST_X_FORWARDED_FOR)
    return {"usage": None if user.role == "service" else await request.app.state.chat_accounts.usage(user, address)}


class Question(BaseModel):
    role: Literal["patient", "admin"]
    mrn: Optional[str] = Field(None, max_length=50)
    address: str = Field(max_length=100)


@router.post("/questions", dependencies=[Depends(require_service)])
async def count_question(body: Question, request: Request):
    """For the chat service, where it runs apart from this one. It knows who asks, and from where."""
    return (await request.app.state.chat_accounts.ask(User(body.role, body.mrn), body.address))._asdict()


def _reason(record: Dict[str, Any]) -> str:
    asked = f"Asked more than {record['limit']} questions in an hour"
    return asked if record["step"] == 1 else f"{asked}, {record['step']} times in a row"


@router.get("/accounts", dependencies=[Depends(require_admin)])
async def stopped_accounts(request: Request, store: DataStore = Depends(get_store)):
    """Who is blocked or paused. An address is never shown, only a short code that is the same for the same one."""
    accounts = request.app.state.chat_accounts
    found = await accounts.stopped()
    names = {p["mrn"]: p["name"] for p in await list_patients(PatientRecord(store))} if found else {}
    now, limits = accounts.clock(), rules()
    items = []
    for record in found:
        usage = policy.describe(record, limits, now)
        items.append({
            "id": record["key"], "visitor": record["visitor"],
            "account": {"role": record["role"], "mrn": record["mrn"], "name": names.get(record["mrn"])},
            "reason": _reason(record), "since": policy.written(record["since"]),
            **{field: usage[field] for field in ("state", "offense", "blocked_until", "blocked_for")},
        })
    return {"items": items}


@router.post("/accounts/{id}/unblock", status_code=204, dependencies=[Depends(require_admin)])
async def unblock(id: str, request: Request):
    if not await request.app.state.chat_accounts.unblock(id):
        raise HTTPException(status_code=404, detail="This account isn't blocked any more")
    logger.info("An admin unblocked an account")


@asynccontextmanager
async def lifespan(app):
    # The agents' store: on the live site it's a database, so a block outlasts a restart
    app.state.chat_accounts = Accounts(app.state.agents.store, rules)
    yield


feature = Feature("limits", router, lifespan)
