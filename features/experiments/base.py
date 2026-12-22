"""What an experiment is made of. See docs/design-experiments.md."""
import hashlib
import json
from dataclasses import asdict, dataclass
from typing import Any, Awaitable, Callable, Dict, NamedTuple, Optional, Tuple


@dataclass(frozen=True)
class Target:
    """What we want a rate to be. Set before the first run on the live site, so that it can't be fitted to the results."""

    rate: float
    why: str
    agreed: bool = False  # False: a proposal. Only Joe can agree to it


@dataclass(frozen=True)
class Measure:
    id: str
    title: str
    success: str  # What counts as a success, in words for the page
    judged_by: str = "code"  # Or "model"
    target: Optional[Target] = None

    def describe(self) -> Dict[str, Any]:
        return {"id": self.id, "title": self.title, "success": self.success, "judged_by": self.judged_by,
                **({"target": asdict(self.target)} if self.target else {})}


@dataclass(frozen=True)
class Question:
    id: str
    patient: str  # Whose record it is asked about
    text: str  # What the visitor types
    expected: str  # What a good answer does, in words for the page
    measures: Tuple[str, ...]  # Which measures it counts for


@dataclass(frozen=True)
class Part:
    """Some of the questions, asked together in one run."""

    id: str
    title: str
    about: str
    questions: Tuple[Question, ...]
    # "measure": these results are the ones to quote. "improve": looked at while changing the chat, so its numbers flatter
    purpose: str = "measure"


class Verdict(NamedTuple):
    success: Optional[bool]  # None: it can't be said, so it isn't counted
    why: str


class Judged(NamedTuple):
    verdicts: Dict[str, Verdict]  # By measure
    cost_usd: float = 0.0  # Of a model that judges


class JudgeFailed(Exception):
    """The judge couldn't be asked. The message is fit to show."""

    def __init__(self, message: str, cost_usd: float = 0.0):
        super().__init__(message)
        self.cost_usd = cost_usd


@dataclass(frozen=True)
class Experiment:
    id: str
    title: str
    question: str  # What we want to know
    subject: str  # "chat", or later an agent
    about: str
    limits: str  # What its numbers can't show
    measures: Tuple[Measure, ...]
    parts: Tuple[Part, ...]
    # Raise these when questions or judging change. Runs are only compared if both are the same
    questions_version: int
    judge_version: int
    # Gets the question, a chat.Answer, and a language model for what code can't judge, or None if there is none here
    judge: Callable[[Question, Any, Any], Awaitable[Judged]]

    def part(self, id: str) -> Optional[Part]:
        return next((part for part in self.parts if part.id == id), None)


def fingerprint(value: Any) -> str:
    """Changes when the value does, so a forgotten version number still shows."""
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:10]


def questions_fingerprint(part: Part) -> str:
    return fingerprint([[q.id, q.patient, q.text, q.expected, list(q.measures)] for q in part.questions])
