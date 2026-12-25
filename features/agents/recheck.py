"""
Check a code match again, some time after it was approved. By fixed rules, without a model. It changes nothing in the record.

Two questions: do the lab's name and unit still fit the standard test by the rules of today, and do the results read with the match look
like that test, compared with the patient's other results of it? A match that looks wrong gets one item in the queue of the visitor whose
case it is, where it can be undone. Every check is kept in the audit trail. See docs/design-agents.md.
"""
import logging
import time
from datetime import datetime, timedelta
from typing import Any, Dict, List, Set, Tuple

from features.agents import audit
from features.agents.desk import ACTIONS, Desk
from features.agents.messages import QUEUE, ask_unless_changed
from features.agents.review import big_change, place_of
from features.agents.runner import CASES
from features.agents.undo import ENDED, affected, matches_of
from features.lab_feed.catalog import BY_LOINC
from features.lab_feed.hl7 import Hl7Error, Message
from features.lab_feed.ingest import LOCAL, MESSAGES
from features.patient_record.record import LABS, PatientRecord
from service_db_api.db.base import DataStore, DuplicateRecordError, Record

logger = logging.getLogger(__name__)

DAYS = (7, 30)  # After a match was approved
LOOKS_WRONG, NO_PROBLEM, NO_RESULT = "looks_wrong", "no_problem_found", "no_result"
# Of what Desk.evidence checks, the parts that a rule of today can change
RULES = ("The standard test exists", "The lab's name for the test fits", "The unit fits")
# True whether the results never arrived, the lab corrected them since, or a restart lost them. The record can't always tell which
NONE_LEFT = "No result in the record comes from this match"
VALUES = "values"  # The kind of a problem that the values show. The others are named by their rule
BUDGET = 60  # Seconds. Well below how long scripts/check_matches.py waits. What is left over waits for the next run


class _KeptDesk(Desk):
    """A desk that can still read the lab's message when the record has lost it: the case keeps a copy of its own."""

    async def messages(self, order: str) -> List[Dict[str, Any]]:
        if found := await super().messages(order):
            return found
        raw = self.case["raw"]
        if not raw or order != self.case["order"]:
            return []
        try:
            id = Message(raw).first("MSH").field(10)
        except Hl7Error:
            return []
        return [{"control_id": id, "raw": raw, "mrn": self.case["mrn"], "status": "processed", "error": None, "received_at": ""}]


async def check_matches(record: PatientRecord, store: DataStore, at: datetime, budget: float = BUDGET) -> Dict[str, int]:
    """
    Check every match that is due at `at` and hasn't been checked for that day yet, so that a missed run is caught up.

    Returns counts only, of matches, and of cases for the rest:
    `still_open` have a match that is due but can't be undone until they end, so they are left for later.
    `left` are due, but there was no time within the budget: the next run takes them.
    `failed` could not be checked, for the first time. `failed_before` couldn't on an earlier run either.
    """
    started = time.monotonic()
    counts = {"checked": 0, LOOKS_WRONG: 0, NO_PROBLEM: 0, NO_RESULT: 0, "still_open": 0, "left": 0, "failed": 0, "failed_before": 0}
    cases = await store.find(CASES, leave_out=("messages", "queue"))
    marks = {a["key"] for a in await store.find(ACTIONS, leave_out=("result",))}  # Once, and not for each match
    for found in cases:
        try:
            if not _due(found, at, marks):
                continue
            if found["state"] not in ENDED:
                counts["still_open"] += 1
            elif time.monotonic() - started >= budget:
                counts["left"] += 1
            else:
                await _check_case(record, store, found["id"], at, counts)
                if _failure(found) in marks:
                    await store.delete_one(ACTIONS, {"key": _failure(found)})
        except Exception:  # The others still get theirs, and this one is tried again next time
            logger.exception("The matches of case %s could not be checked", found.get("id"))
            counts["failed_before" if _failure(found) in marks else "failed"] += 1
            await _note_failure(store, found)
    logger.info("Code matches checked again: %s", counts)
    return counts


async def _check_case(record: PatientRecord, store: DataStore, id: str, at: datetime, counts: Dict[str, int]) -> None:
    async with record.lock([f"undo:{id}"]):  # So that nothing is undone halfway through a check
        case = await store.find_one(CASES, {"id": id})
        if not case:
            return
        marks = {a["key"] for a in await store.find(ACTIONS, {"case": id}, leave_out=("result",))}  # Another run may have been quicker
        for match, days in _due(case, at, marks):
            finding = await _check(record, store, case, match, days, at)
            counts["checked"] += 1
            counts[finding] += 1


def _failure(case: Record) -> str:
    return f"{case.get('id')}:check:failed"


async def _note_failure(store: DataStore, case: Record) -> None:
    """Remember that a case failed, so that one with damaged data is reported as new only once."""
    try:
        await store.insert(ACTIONS, {"key": _failure(case), "case": case.get("id"), "state": "failed", "result": None})
    except DuplicateRecordError:
        pass
    except Exception:  # Then it counts as new next time too
        logger.exception("The failure of case %s could not be noted", case.get("id"))


def _key(case: Record, match: Dict[str, Any], days: int) -> str:
    return f"{case['id']}:check:{match['local_code']}:{match['standard_code']}:{days}"


def _due(case: Record, at: datetime, marks: Set[str]) -> List[Tuple[Dict[str, Any], List[int]]]:
    """The case's matches that are still in force and old enough, each with the days it hasn't been checked for."""
    due = []
    for match in {m["local_code"]: m for m in matches_of(case)}.values():  # A later match of a code replaces the earlier one
        if match["undone"] and match["undone"]["finished"]:
            continue
        age = at - datetime.fromisoformat(match["at"])
        days = [d for d in DAYS if age >= timedelta(days=d) and _key(case, match, d) not in marks]
        if days:
            due.append((match, days))
    return due


async def _check(record: PatientRecord, store: DataStore, case: Record, match: Dict[str, Any], days: List[int], at: datetime) -> str:
    """Check one match, tell a person if it looks wrong, and write it down. Returns the finding."""
    results = await affected(record, case, match)
    rules = await _KeptDesk(record, store, case).evidence(match["message_id"], match["local_code"], match["standard_code"])
    readable = any(e["check"] == "The lab's message uses this code" and e["ok"] for e in rules)
    broken = [e for e in rules if e["check"] in RULES and not e["ok"]] if readable else []
    unlike, unsaid = await _compare(record, case, match, results)
    problems = [f"{e['check']}: no. {e['detail']}." for e in broken] + unlike
    kinds = [e["check"] for e in broken] + ([VALUES] if unlike else [])

    if problems:
        finding, detail = LOOKS_WRONG, " ".join(problems) + ("" if results else f" {NONE_LEFT}.")
    elif not results:
        finding = NO_RESULT
        detail = f"{NONE_LEFT}, so there were no values to compare. " + (
            "The lab's name and unit still fit the test." if readable else "The lab's message is gone too, so its name and unit couldn't be checked.")
    else:
        finding = NO_PROBLEM
        detail = " ".join(["The lab's name and unit still fit the test." if readable else "The lab's name and unit couldn't be checked.", unsaid])

    if problems:
        await _tell(store, case, match, max(days), kinds, detail)
    # One event for one check, also if two copies of the app make it, or it's made again after a write that failed
    await audit.checked(store, case, match, max(days), finding, detail, results, once=_key(case, match, max(days)))
    for d in days:  # Last, so that a check that was cut short is made again
        try:
            await store.insert(ACTIONS, {"key": _key(case, match, d), "case": case["id"], "state": "done",
                                         "result": {"finding": finding, "at": at.isoformat()}})
        except DuplicateRecordError:
            pass
    return finding


async def _compare(record: PatientRecord, case: Record, match: Dict[str, Any], results: List[Record]) -> Tuple[List[str], str]:
    """
    Do the results read with the match look like this test? Returns what doesn't, and else what can be said.

    Each is compared with the patient's other result of the same test that is nearest in time, by the lab review's fixed rules.
    """
    test = BY_LOINC.get(match["standard_code"])
    if not test or not results:
        return [], ""
    ours = {r["id"] for r in results}
    same = [r for r in await record.observations(case["mrn"], LABS)
            if r["id"] not in ours and r["resource"]["code"]["coding"][0]["code"] == test.loinc
            and r["resource"].get("valueQuantity", {}).get("unit") == test.unit]
    others = [r["resource"] for r in await _named_by_the_lab(record, case["mrn"], test.loinc, same)]
    problems, compared, alone = [], 0, 0
    for result in (r["resource"] for r in results):
        if "valueQuantity" not in result:
            continue
        value, taken = result["valueQuantity"]["value"], datetime.fromisoformat(result["effectiveDateTime"])
        limits = (result.get("referenceRange") or [{}])[0]
        low, high = limits.get("low", {}).get("value", test.low), limits.get("high", {}).get("value", test.high)
        shown = f"{test.name.split(' [')[0]} {value:g} {test.unit}"
        if not others:
            alone += 1
            if place_of(value, test.low, test.high)[2]:  # By the range of the test that it's read as
                problems.append(f"{shown} is far outside the usual range of this test, and there's no other result to compare with.")
            continue
        compared += 1
        nearest = min(others, key=lambda o: abs(datetime.fromisoformat(o["effectiveDateTime"]) - taken))["valueQuantity"]["value"]
        if big_change(value, low, high, nearest):
            problems.append(f"{shown} is a big change from {nearest:g}, the patient's nearest other result.")
        elif place_of(value, low, high)[2] and not any(place_of(o["valueQuantity"]["value"], low, high)[2] for o in others):
            problems.append(f"{shown} is far outside its range, and no other result of the patient is.")
    if compared:
        return problems, "Compared with the patient's other results, the values look like it."
    if alone:
        return problems, "There is no other result of this test to compare with, and no value is far outside its usual range."
    return problems, "The values are words, not numbers, so they weren't compared."


async def _named_by_the_lab(record: PatientRecord, mrn: str, loinc: str, results: List[Record]) -> List[Record]:
    """
    Of these results, those that didn't need a match to be read: the lab named the standard test itself, or CarePath added them.

    A result that was read through a lab's own code may be as wrong as the one being checked, so it can't vouch for it.
    """
    if not results:
        return []
    named = set()
    for entry in await record.store.find(MESSAGES, {"mrn": mrn}):
        try:
            message = Message(entry["raw"])
        except Hl7Error:
            continue
        if any(message.component(obx.field(3), 1) == loinc and message.component(obx.field(3), 3) != LOCAL for obx in message.all("OBX")):
            named.add(entry["message_key"])
    return [r for r in results if not r.get("message_key") or r["message_key"] in named]


async def _tell(store: DataStore, case: Record, match: Dict[str, Any], days: int, kinds: List[str], detail: str) -> None:
    """One item for each match. One that a person has closed is opened again only for a kind of problem it didn't have before."""
    ref = f"check:{case['id']}:{match['local_code']}:{match['standard_code']}"
    for _ in range(3):  # Until what was read is still so when it's written: a person may close the item meanwhile
        earlier = await store.find_one(QUEUE, {"key": f"{case['visitor']}:{ref}"})
        if earlier and earlier["state"] == "closed" and set(kinds) <= set(earlier["check"]["kinds"]):
            return
        if await ask_unless_changed(
            store, case["visitor"], "check", ref, earlier, mrn=case["mrn"], patient_name=case["patient_name"], case_id=case["id"],
            title=f"A code match looks wrong: {match['local_code']} read as {match['test']}",
            reason=f"Checked {days} days after it was approved. {detail}",
            check={"local_code": match["local_code"], "standard_code": match["standard_code"], "kinds": kinds},
        ):
            return
    raise RuntimeError("The queue item kept changing")  # The check is made again next time
