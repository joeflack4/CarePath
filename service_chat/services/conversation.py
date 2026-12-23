"""
The earlier turns of a conversation, as the model gets them.

They come from the chat history in the DB API, never from the browser, so nobody can make up an earlier answer. The history keeps
every turn, and the page shows them all. Only what the model gets is chosen here.
"""
from typing import Any, Dict, List, NamedTuple

from carepath_common.conversations import MAX_TURNS


class Turn(NamedTuple):
    question: str
    answer: str


def earlier_turns(log: Dict[str, Any]) -> List[Turn]:
    """
    What the model is told about the conversation so far, oldest first.

    This is the only place that decides it, so shortening a long conversation (#118) belongs here. The rules and the record aren't
    part of it: rag_service.py sends them fresh every time.
    """
    turns, question = [], None
    for message in log.get("messages") or []:
        if message.get("role") == "user":
            question = message.get("content") or ""
        elif question is not None:
            if not message.get("refused"):  # A refused question never goes to the model again
                turns.append(Turn(question, _without_notice(message)))
            question = None
    return turns[-(MAX_TURNS - 1):]  # Two tabs at once can go a little over the limit


def _without_notice(message: Dict[str, Any]) -> str:
    """The notice about an emergency is ours, not the model's. It would only copy it."""
    text, notice = message.get("content") or "", message.get("notice")
    if notice and text.startswith(notice):
        return text[len(notice):].strip() or "(Told to call the local emergency number.)"
    return text
