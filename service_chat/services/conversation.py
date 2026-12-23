"""
The conversation so far, read from the chat history in the DB API and never from the browser, so nobody can make up an earlier answer.

The history keeps every turn, and the page shows them all. shorten.py chooses what the model gets of a long one.
"""
from typing import Any, Dict, List, NamedTuple, Sequence

# Characters in a token, until the provider has counted a prompt of this conversation. Our prompts have about this many
PER_TOKEN, PER_TOKEN_RANGE = 3.0, (1.0, 5.0)


class Turn(NamedTuple):
    question: str
    answer: str
    number: int = 0  # Which question of the conversation it was, from 1, the refused ones counted


class Notes(NamedTuple):
    """What the model gets instead of the oldest turns."""
    text: str = ""
    questions: int = 0  # How many questions they stand for, from the first


class Past(NamedTuple):
    turns: Sequence[Turn] = ()  # Every one that wasn't refused, oldest first
    notes: Notes = Notes()  # As they were kept with an earlier question
    per_token: float = PER_TOKEN


def past_of(log: Dict[str, Any]) -> Past:
    notes = log.get("notes") or {}
    return Past(earlier_turns(log), Notes(notes.get("text") or "", notes.get("questions") or 0), _per_token(log))


def earlier_turns(log: Dict[str, Any]) -> List[Turn]:
    turns, question, number = [], None, 0
    for message in log.get("messages") or []:
        if message.get("role") == "user":
            question, number = message.get("content") or "", number + 1
        elif question is not None:
            if not message.get("refused"):  # A refused question never goes to the model again
                turns.append(Turn(question, _without_notice(message), number))
            question = None
    return turns


def _per_token(log: Dict[str, Any]) -> float:
    """From the provider's own count of the last prompt. It depends on the language and on how many numbers there are."""
    for message in reversed(log.get("messages") or []):
        if message.get("tokens_in") and message.get("characters_in"):
            low, high = PER_TOKEN_RANGE
            return min(high, max(low, message["characters_in"] / message["tokens_in"]))
    return PER_TOKEN


def _without_notice(message: Dict[str, Any]) -> str:
    """The notice about an emergency is ours, not the model's. It would only copy it."""
    text, notice = message.get("content") or "", message.get("notice")
    if notice and text.startswith(notice):
        return text[len(notice):].strip() or "(Told to call the local emergency number.)"
    return text
