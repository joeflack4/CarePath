"""
The lab review agent: looks at new results, and decides what the patient hears and what a person sees first.

Fixed rules find what is unusual. When they find nothing, Jev may still ask for a person (second_opinion.py). Otherwise the patient gets
fixed wording at once. When a person is asked, a model writes an explanation, code checks its words, and the person decides. The model
never decides, and it doesn't diagnose.
"""
import asyncio
import logging
import uuid
from datetime import date, datetime
from typing import Any, Callable, Dict, List, NamedTuple, Optional, Sequence, Set, Tuple

from features.agents.messages import add_draft, ask_person, tell_patient
from features.agents.model import Model, ModelError
from features.agents.second_opinion import SecondOpinions, result_facts
from features.agents.wording import check_explanation
from features.lab_feed.hl7 import Hl7Error, Message
from features.patient_record.record import OBSERVATIONS, PatientRecord
from features.patient_record.resources import patient_name
from service_db_api.db.base import DataStore, Record

logger = logging.getLogger(__name__)

PLAIN_UNITS = {"10*3/uL": "thousand per microliter"}
TRIES = 2
FAR = 0.5  # Outside the range by more than this part of its width is far outside
JUMP = 0.6  # A move of more than this part of the range's width since the last result is a big change

PROMPT = (
    "You help a pediatric clinic explain lab results to patients and parents. Write 2 to 4 short sentences in plain words: what the test "
    "measures, what the value is, and whether it's above, below or inside the range that came with it. End by saying that the care team can "
    "explain what it means for them. Speak to the patient as you. Use only the facts you get, with their numbers as written. Don't name any illness or possible cause. "
    "Don't give advice about medicine, food or anything else to do. Don't say that things are fine, serious or worrying. No greeting, no "
    "lists and no formatting."
)


class Finding(NamedTuple):
    test: str
    shown: str
    range: Optional[str]
    side: Optional[str]  # low, within or high
    before: Optional[str]
    flags: List[str]
    urgent: bool
    corrected_from: Optional[str] = None
    earlier: Tuple[float, ...] = ()  # Newest first, for the person who looks


def _value(resource: Dict[str, Any]) -> Optional[float]:
    return resource.get("valueQuantity", {}).get("value")


def _shown(resource: Dict[str, Any]) -> str:
    quantity = resource.get("valueQuantity")
    return f"{quantity['value']:g} {PLAIN_UNITS.get(quantity['unit'], quantity['unit'])}" if quantity else "Words, not a number"


def place_of(value: float, low: float, high: float) -> Tuple[str, List[str], bool]:
    """The fixed rule for one number: where it lies, whether that is unusual, and whether it's urgent."""
    side, flags = "low" if value < low else "high" if value > high else "within", []
    urgent = max(low - value, value - high) > FAR * (high - low)
    if side != "within":
        flags.append(f"{'Far ' if urgent else ''}{'below' if side == 'low' else 'above'} its range".capitalize())
    return side, flags, urgent


def big_change(value: float, low: float, high: float, before: Optional[float]) -> bool:
    """The fixed rule for a change since the last result."""
    return before is not None and abs(value - before) > JUMP * (high - low)


def look_at(record: Record, earlier: Optional[Record]) -> Finding:
    """What is unusual about one result, by fixed rules. Its text, if it has any, stays out: it was written outside."""
    resource, flags, urgent = record["resource"], [], False
    value, side = _value(resource), None
    limits = (resource.get("referenceRange") or [{}])[0]
    low, high = limits.get("low", {}).get("value"), limits.get("high", {}).get("value")
    before = _value(earlier["resource"]) if earlier else None
    if value is None:
        flags.append("It's text, not a number")
    elif low is not None and high is not None:
        side, flags, urgent = place_of(value, low, high)
    coded = (resource.get("interpretation") or [{}])[0].get("coding", [{}])[0].get("code")
    if coded in ("LL", "HH"):
        urgent = True
        flags.append("The lab marked it as critical")
    if record["version"] > 1:
        flags.append("It corrects an earlier result")
    if None not in (value, low, high) and big_change(value, low, high, before):
        flags.append("A big change since the last one")
    corrected_from = _shown(record["previous"][-1]) if record["previous"] and value is not None else None
    return Finding(resource["code"]["text"], _shown(resource), None if low is None else f"{low:g} to {high:g}", side,
                   _shown(earlier["resource"]) if earlier and before is not None else None, flags, urgent, corrected_from)


def numbers_of(added: List[Record], history: List[Record]) -> Optional[List[Dict[str, Any]]]:
    """
    The new results with their earlier ones, newest first, as bare numbers. None if they don't show what the rules know:
    one isn't a number with a range, or corrects an earlier result.
    """
    if any(record["version"] > 1 for record in added):
        return None
    found = []
    for record in added:
        resource = record["resource"]
        limits = (resource.get("referenceRange") or [{}])[0]
        low, high = limits.get("low", {}).get("value"), limits.get("high", {}).get("value")
        if None in (_value(resource), low, high):
            return None
        at = datetime.fromisoformat(resource["effectiveDateTime"])
        found.append({
            "test": resource["code"]["text"], "value": _value(resource), "unit": resource["valueQuantity"]["unit"], "low": low, "high": high,
            "previous": [{"value": _value(r["resource"]), "days_ago": (at - datetime.fromisoformat(r["resource"]["effectiveDateTime"])).total_seconds() / 86400}
                         for r in reversed(_same_test(record, history)) if _value(r["resource"]) is not None],
        })
    return found


def _same_test(record: Record, history: List[Record]) -> List[Record]:
    """The earlier results of the same test, oldest first."""
    code, at = record["resource"]["code"]["coding"][0]["code"], record["resource"]["effectiveDateTime"]
    return [r for r in history if r["id"] != record["id"] and r["resource"]["code"]["coding"][0]["code"] == code
            and r["resource"]["effectiveDateTime"] <= at]


def facts_for(findings: List[Finding]) -> Tuple[str, Dict[str, Set[str]]]:
    """What the model may use, as plain lines of numbers and known names. Nothing in them was written by a person."""
    place = {"low": "below", "high": "above", "within": "inside"}
    lines = []
    for f in findings:
        if f.side:
            line = f"- {f.test}: {f.shown}, {place[f.side]} the range of {f.range}."
            line += f" This corrects the lab's earlier value of {f.corrected_from}." if f.corrected_from else ""
            lines.append(line + (f" A different, earlier result was {f.before}." if f.before and not f.corrected_from else ""))
        else:
            lines.append(f"- {f.test}: the lab sent words and not a number.")
    return "\n".join(lines), {f.test: {f.side} for f in findings if f.side}


def what_to_explain(findings: List[Finding]) -> Dict[str, Any]:
    """What words about these results have to agree with, in a form that can be stored."""
    facts, sides = facts_for(findings)
    return {"facts": facts, "sides": {test: sorted(where) for test, where in sides.items()}, "corrects": any(f.corrected_from for f in findings)}


def check_words(text: str, about: Dict[str, Any], wider: bool) -> List[Dict[str, Any]]:
    """The same checks, whoever wrote the words."""
    return check_explanation(text, about["facts"], {test: set(where) for test, where in about["sides"].items()}, about["corrects"], wider)


class Reviewer:
    def __init__(self, record: PatientRecord, store: DataStore, model: Model, second: Optional[SecondOpinions] = None,
                 wider_checks: bool = True):
        self.record = record
        self.store = store
        self.model = model
        self.second = second
        self.wider_checks = wider_checks

    async def review(self, control_id: str, visitor: str, may_use_model: Callable[[], bool] = lambda: True,
                     compare_with: Sequence[str] = (), may_ask_second: bool = True) -> Optional[Dict[str, Any]]:
        """
        Look at the results that one lab message added. Returns what happened, or None if it added none.

        `compare_with` are the orders with the earlier results, oldest first. Without them, those are the patient's last ones.
        """
        added = await self.record.store.find(OBSERVATIONS, {"message_key": control_id})
        if not added:
            return None
        mrn = added[0]["mrn"]
        patient = await self.record.patient(mrn)
        name = patient_name(patient) if patient else mrn
        history = [r for order in compare_with for r in await self.record.order(order)] if compare_with \
            else await self.record.observations(mrn, "laboratory")
        findings = []
        for r in added:
            before = _same_test(r, history)
            numbers = [v for b in reversed(before) if (v := _value(b["resource"])) is not None]
            findings.append(look_at(r, before[-1] if before else None)._replace(earlier=tuple(numbers[:5])))
        findings.sort(key=lambda f: (not f.urgent, not f.flags, f.test))
        unusual = [f for f in findings if f.flags]
        tests = ", ".join(f.test for f in unusual or findings)

        async def second_opinion() -> Optional[Dict[str, Any]]:
            if not self.second or not may_ask_second:
                return None
            try:
                numbers = numbers_of(added, history)
                return await self.second.result(bool(unusual), result_facts(numbers, _age(patient))) if numbers else None
            except Exception:  # Then the rules' decision stands
                logger.exception("New results got no second opinion")
                return None

        said = None if unusual else await second_opinion()  # It takes 2 seconds at most, and usually a tenth of one
        by_jev = bool(said and said["needs_person"])
        if not unusual and not by_jev:
            await tell_patient(self.store, visitor, mrn, "A new lab result is in", self.routine(findings), "standard", f"lab:{control_id}")
            return {"sent": True, "mrn": mrn, "patient_name": name, "queue_id": None, "second_opinion": said}

        standard = (f"New lab results are in your record, with {tests}. Someone at the clinic has looked at them. Open Home to see "
                    "them, and ask your care team what they mean for you.")
        review: Dict[str, Any] = {
            "id": uuid.uuid4().hex, "standard": standard, "control_id": control_id,
            "results": [{"test": f.test, "shown": f.shown, "range": f.range, "flags": f.flags, "earlier": list(f.earlier)}
                        for f in findings],
            "draft": None, "checks": [], "attempts": 0, "model": self.model.name, "cost_usd": 0.0, "failed": [],
            "second_opinion": said, "about": what_to_explain(unusual or findings),
        }
        # A person is asked first. If the model is slow or the app stops meanwhile, only the model's words are missing
        queue_id = await ask_person(
            self.store, visitor, "result", f"lab:{control_id}", mrn=mrn, patient_name=name, review=review,
            urgency="urgent" if any(f.urgent for f in unusual) else "soon", title=f"{'Routine by the rules' if by_jev else 'Unusual result'}: {tests}",
            reason="The fixed rules find nothing unusual, but Jev asks for a person. Compare each value with the earlier ones." if by_jev else
            "; ".join(f"{f.test}: {', '.join(x[0].lower() + x[1:] for x in f.flags)}" for f in unusual) + ".",
        )
        opinion = asyncio.create_task(second_opinion()) if unusual else None  # Meanwhile. The draft doesn't wait for it
        if may_use_model():
            await self._explain(review)
            await add_draft(self.store, visitor, queue_id, review)
        if opinion and (said := await opinion):
            review["second_opinion"] = said
            await add_draft(self.store, visitor, queue_id, review)
        logger.info("Lab review: %s unusual of %s, %s tries", len(unusual), len(findings), review["attempts"])
        return {"sent": False, "mrn": mrn, "patient_name": name, "queue_id": queue_id, "second_opinion": review["second_opinion"]}

    @staticmethod
    def routine(findings: List[Finding]) -> str:
        """Fixed wording. It says where the values are, and not that anything is fine."""
        one = len(findings) == 1
        return (f"{findings[0].test if one else f'{len(findings)} new results'} {'is' if one else 'are'} in your record. "
                f"{'It is' if one else 'All of them are'} inside the range that came with {'it' if one else 'them'}. Open Home to see "
                f"{'it' if one else 'them'}, and ask your care team if you have questions.")

    async def _explain(self, review: Dict[str, Any]) -> None:
        """Have the model write to the patient, and keep only what passes the checks."""
        facts, corrects = review["about"]["facts"], review["about"]["corrects"]
        prompt = PROMPT + (" Say that the lab corrected its earlier value." if corrects else "")
        messages = [{"role": "system", "content": prompt}, {"role": "user", "content": facts}]
        for _ in range(TRIES):
            try:
                reply = await self.model.reply(messages, [])
            except ModelError as error:
                review["failed"].append(str(error))
                return
            text = " ".join(reply.text.split())
            review["attempts"] += 1
            review["cost_usd"] = round(review["cost_usd"] + reply.cost_usd, 8)
            review["checks"] = check_words(text, review["about"], self.wider_checks)
            wrong = [c for c in review["checks"] if not c["ok"]]
            if not wrong:
                review["draft"] = text
                return
            review["failed"].append("; ".join(f"{c['check']}: no. {c['detail']}" for c in wrong))
            messages += [{"role": "assistant", "content": reply.text},
                         {"role": "user", "content": f"That can't be sent. {review['failed'][-1]}. Write it again."}]


def _age(patient: Optional[Dict[str, Any]]) -> Optional[int]:
    born = (patient or {}).get("birthDate")
    return (date.today() - date.fromisoformat(born)).days * 100 // 36525 if born else None


def control_id_of(raw: str) -> Optional[str]:
    try:
        return Message(raw).first("MSH").field(10) or None
    except Hl7Error:
        return None
