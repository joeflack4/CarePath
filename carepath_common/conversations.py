"""What the chat service and the DB API both need to know about a conversation. See docs/api-chat.md."""
from typing import Any, Dict

from pydantic import Field

from carepath_common.settings import AppSettings


class Settings(AppSettings):
    CHAT_QUESTIONS_PER_CONVERSATION: int = Field(ge=1)


MAX_TURNS = Settings().CHAT_QUESTIONS_PER_CONVERSATION


def turns_in(log: Dict[str, Any]) -> int:
    return sum(message.get("role") == "user" for message in log.get("messages") or [])


def turns_left(log: Dict[str, Any]) -> int:
    return max(0, MAX_TURNS - turns_in(log))


def started_by(log: Dict[str, Any], role: str, mrn: str) -> bool:
    """Whether this account started the conversation, and about this patient. Only then may it go on."""
    return log.get("asked_by") == role and log.get("patient_mrn") == mrn
