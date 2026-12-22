"""
A second opinion from Jev, a small decision model by TypeSafe AI: does this need a person?

It gets a proposed code match, or the numbers of a new lab result. It never gets what a visitor typed, a patient's name or a record number,
because TypeSafe may keep what it receives. For lab results that the fixed rules call routine, it may ask for a person. For code matches it's on
trial: its answers are stored and shown, and change nothing. It can never take a person away.
"""
import asyncio
import json
import logging
import math
import time
import uuid
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any, Awaitable, Callable, Dict, List, NamedTuple, Optional, Sequence

import httpx

from service_db_api.db.base import DataStore

logger = logging.getLogger(__name__)

URL = "https://api.typesafe.ai/v1/systemone"
MODEL = "jev-1.16.0"  # Pinned: "jev-latest" moves without notice
PRICE = 0.042e-6  # Dollars for a token in, the list price. Tokens out are free
PATIENCE = 2  # Seconds. It usually takes a tenth of one
OPINIONS = "agent_opinions"
KEEP = 2000  # Opinions, for all visitors together
COMPARED = Path(__file__).parent / "recorded" / "second-opinion.json"  # Made by evals/needs_person.py

SAME_TEST = (
    "A hospital's lab uses its own code. Do the lab's code, name and unit together clearly show that it is the same test as the standard one, "
    "measured in blood? Answer no if any of them points to another substance, another body fluid such as urine, a ratio, or a derived value, "
    "or if they don't say enough."
)
TELL_FAMILY = (
    "New lab results of a child have arrived. Should a careful pediatric nurse look at them before the family is told? Answer yes if a value is "
    "outside its range, or if the values changed in a way that a nurse would want to look at, even inside the range: a steady rise or fall over "
    "several results, a large jump in a short time, or related tests moving together. Answer no for ordinary values with small variation."
)


class Opinion(NamedTuple):
    needs_person: bool
    sure: float  # 0 to 1: how likely Jev finds it that a person is needed
    seconds: float
    cost_usd: float
    model: str = MODEL


class NoOpinion(Exception):
    """Jev can't be asked. Its message never holds the key or what was sent."""


def match_facts(lab_code: str, lab_name: str, lab_unit: str, standard_name: str, standard_unit: str) -> Dict[str, Any]:
    return {"lab": {"code": lab_code[:40], "name": lab_name[:80] or "(none)", "unit": lab_unit[:20] or "(none)"},
            "standard": {"name": standard_name.split(" [")[0], "unit": standard_unit, "measured in": "blood"}}


def result_facts(results: Sequence[Dict[str, Any]], age_years: Optional[int] = None) -> Dict[str, Any]:
    """`results`: test, value, unit, low, high and the earlier ones, newest first, as {"value", "days_ago"}."""
    lines: List[str] = []
    for r in results:
        place = "below" if r["value"] < r["low"] else "above" if r["value"] > r["high"] else "inside"
        before = "; ".join(f"{p['value']:g} {_ago(p['days_ago'])}" for p in r["previous"][:5]) or "none"
        lines.append(f"{r['test']}: {r['value']:g} {r['unit']} today, {place} its range of {r['low']:g} to {r['high']:g}. "
                     f"Earlier results, newest first: {before}")
    return {**({"child's age in years": age_years} if age_years is not None else {}), "results": lines}


def _ago(days: float) -> str:
    return "the same day" if days < 1 else "1 day before" if round(days) == 1 else f"{round(days)} days before"


class Jev:
    # From this probability on, a person is needed. Chosen on one half of the test sets and judged on the other (evals/needs_person.py)
    MATCH_DOUBT = 0.4  # Low, because a missed wrong match is worse than a needless doubt
    RESULT_DOUBT = 0.9  # High, because this holds a message back. At 0.5 it raised many ordinary changes from day to day
    patience = PATIENCE

    def __init__(self, key: str):
        self._client = httpx.AsyncClient(timeout=PATIENCE, headers={"Authorization": f"Bearer {key}"})

    async def close(self) -> None:
        await self._client.aclose()

    async def match(self, facts: Dict[str, Any]) -> Opinion:
        """Should a person doubt this code match?"""
        same, seconds, cost = await self._ask(facts, SAME_TEST)
        return Opinion(1 - same >= self.MATCH_DOUBT, round(1 - same, 3), seconds, cost)

    async def result(self, facts: Dict[str, Any]) -> Opinion:
        """Should a person see these results before the family hears about them?"""
        look, seconds, cost = await self._ask(facts, TELL_FAMILY)
        return Opinion(look >= self.RESULT_DOUBT, round(look, 3), seconds, cost)

    async def _ask(self, state: Dict[str, Any], question: str) -> tuple[float, float, float]:
        started = time.perf_counter()
        try:
            # httpx would allow this much for each read. This is for the whole call
            response = await asyncio.wait_for(self._client.post(URL, json={
                "model": MODEL, "state": state, "questions": {"answer": {"type": "noul", "instructions": question}}}), self.patience)
            response.raise_for_status()
            body = response.json()
            yes = float(body["answers"]["answer"]["noul"])
            cost = int(body["usage"]["input_tokens"]) * PRICE
            if not (math.isfinite(yes) and 0 <= yes <= 1):
                raise ValueError("Not a probability")
        except httpx.HTTPStatusError as error:
            raise NoOpinion(f"Jev answered with an error ({error.response.status_code})") from None
        except (httpx.HTTPError, asyncio.TimeoutError) as error:
            raise NoOpinion(f"Jev did not answer ({type(error).__name__})") from None
        except (ValueError, KeyError, TypeError, OverflowError):
            raise NoOpinion("Jev's answer could not be read") from None
        return yes, round(time.perf_counter() - started, 3), round(cost, 8)


class SecondOpinions:
    """Asks Jev after the rules have decided, and keeps what both said. It never raises an error: without an answer, the rules stand."""

    def __init__(self, jev: Jev, store: DataStore, may_ask: Callable[[], bool] = lambda: True):
        self.jev = jev
        self.store = store
        self.may_ask = may_ask  # False when the day's limit is reached

    async def match(self, rules: bool, facts: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        return await self._ask("match", rules, self.jev.match, facts)

    async def result(self, rules: bool, facts: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        return await self._ask("result", rules, self.jev.result, facts)

    async def _ask(self, kind: str, rules: bool, ask: Callable[[Dict[str, Any]], Awaitable[Opinion]],
                   facts: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """`rules`: do the fixed rules want a person?"""
        opinion = None
        try:
            if not self.may_ask():
                return None
            try:
                opinion = await ask(facts)
            except NoOpinion as error:
                logger.warning("No second opinion: %s", error)
            await self.store.insert(OPINIONS, {
                "id": uuid.uuid4().hex, "at": datetime.now(timezone.utc).isoformat(), "kind": kind, "rules": rules, "model": MODEL,
                "jev": opinion.needs_person if opinion else None, "sure": opinion.sure if opinion else None,
                "seconds": opinion.seconds if opinion else None, "cost_usd": opinion.cost_usd if opinion else 0.0,
            })
            if await self.store.count(OPINIONS) > KEEP:
                for old in await self.store.find(OPINIONS, sort_desc="at", skip=KEEP, limit=5):
                    await self.store.delete_one(OPINIONS, {"id": old["id"]})
        except Exception:  # Whatever it is, the rules' decision stands and the case goes on
            logger.exception("A second opinion could not be kept")
        return {**opinion._asdict(), "rules": rules} if opinion else None


async def tally(store: DataStore) -> Dict[str, Dict[str, int]]:
    """How often Jev and the rules agreed in the app, over all visitors. Who was right isn't known here."""
    counts = {kind: {"asked": 0, "both": 0, "neither": 0, "only_jev": 0, "only_rules": 0, "no_answer": 0} for kind in ("match", "result")}
    names = {(True, True): "both", (False, False): "neither", (True, False): "only_jev", (False, True): "only_rules"}
    for said in await store.find(OPINIONS):
        mine = counts[said["kind"]]
        mine["asked"] += 1
        mine["no_answer" if said["jev"] is None else names[said["jev"], said["rules"]]] += 1
    return counts


@lru_cache(maxsize=1)
def compared() -> Optional[Dict[str, Any]]:
    """The comparison (evals/needs_person.py): for each kind and way, how many were missed and how many were needless."""
    if not COMPARED.exists():
        return None
    data = json.loads(COMPARED.read_text(encoding="utf-8"))
    kinds = []
    for kind in dict.fromkeys(r["kind"] for r in data["runs"]):
        ways = []
        for way in dict.fromkeys(r["way"] for r in data["runs"]):
            runs = [r for r in data["runs"] if r["kind"] == kind and r["way"] == way]
            ways.append({"way": way, "missed": sum(r["want"] and not r["got"] for r in runs),
                         "needless": sum(r["got"] and not r["want"] for r in runs)})
        first = [r for r in data["runs"] if r["kind"] == kind and r["way"] == "rules"]
        kinds.append({"kind": kind, "needed": sum(r["want"] for r in first), "fine": sum(not r["want"] for r in first), "ways": ways})
    return {"run_at": data["run_at"], "kinds": kinds}
