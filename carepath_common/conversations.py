"""What the chat service and the DB API both need to know about a conversation. See docs/api-chat.md."""
from typing import Any, Dict

# Questions in one conversation, the refused ones too. Each question sends the earlier ones along, so a long conversation costs
# more and gives old turns more weight. #118 will shorten what is sent, and can then raise this
MAX_TURNS = 10


def turns_in(log: Dict[str, Any]) -> int:
    return sum(message.get("role") == "user" for message in log.get("messages") or [])


def turns_left(log: Dict[str, Any]) -> int:
    return max(0, MAX_TURNS - turns_in(log))


def started_by(log: Dict[str, Any], role: str, mrn: str) -> bool:
    """Whether this account started the conversation, and about this patient. Only then may it go on."""
    return log.get("asked_by") == role and log.get("patient_mrn") == mrn
