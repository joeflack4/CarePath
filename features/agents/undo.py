"""
Undo a code match that turns out to be wrong, and take back the results that were read with it.

A match holds for one case only, so what it affected are the results of the lab's messages that this case put through. A result that is taken
back stays in the record, marked as entered in error, or goes back to the value it had before. The lab's message counts as rejected again, so
that it can be put through once somebody knows what the code means.
"""
import uuid
from typing import Any, Dict, List

from features.agents import audit
from features.agents.messages import now
from features.agents.runner import CASES
from features.lab_feed.catalog import BY_LOINC
from features.lab_feed.hl7 import Message
from features.lab_feed.ingest import LOCAL, MESSAGES
from features.patient_record.record import PatientRecord
from service_db_api.db.base import DataStore, Record

ENDED = ("done", "stopped")


class CantUndo(Exception):
    """The message says why, for the visitor."""


def _name(code: str) -> str:
    return BY_LOINC[code].name.split(" [")[0] if code in BY_LOINC else code


def matches_of(case: Record) -> List[Dict[str, Any]]:
    """The matches this case made: who allowed each, when, on what evidence, and whether it was undone. Oldest first."""
    found: List[Dict[str, Any]] = []
    approval: Record = {}
    for step in case["steps"]:
        if step.get("tool") != "add_code_match":
            continue
        if step["kind"] == "approval":
            approval = step if step["approved"] else {}
            continue
        result = step.get("result")
        if step.get("refused") or not isinstance(result, dict) or result.get("status") != "matched":
            continue
        args, asked = step["args"], approval if approval.get("args") == step["args"] else {}
        found = [m for m in found if m["local_code"] != args["local_code"] or m["standard_code"] != args["standard_code"]]
        found.append({
            "local_code": args["local_code"], "standard_code": args["standard_code"], "test": _name(args["standard_code"]),
            "message_id": args["message_id"], "reason": args["reason"],
            "approved_by": asked.get("by"),  # None: nobody was asked, because the visitor had set the tool to on
            "at": asked.get("at") or step["at"], "evidence": asked.get("evidence") or step.get("evidence") or [],
            "undone": next((u for u in case.get("undone") or [] if (u["local_code"], u["standard_code"]) == (args["local_code"], args["standard_code"])), None),
        })
    return found


async def _affected(record: PatientRecord, case: Record, match: Dict[str, Any]) -> List[Record]:
    """The results in the record that came from this case's messages by this match. Those the lab has corrected since aren't among them."""
    tried = {s["args"]["message_id"] for s in case["steps"] if s.get("tool") == "replay_message" and s["kind"] == "tool" and not s.get("refused")}
    ids = set()
    for id in tried:
        # Also a message that counts as rejected again, because another of its matches was undone: its other results are still there
        entry = await record.store.find_one(MESSAGES, {"control_id": id, "order_number": case["order"]})
        if not entry:
            continue
        message = Message(entry["raw"])
        if any(message.component(obx.field(3), 1) == match["local_code"] and message.component(obx.field(3), 3) == LOCAL for obx in message.all("OBX")):
            ids.add(id)
    return [r for r in await record.results(case["order"])
            if r["message_key"] in ids and r["resource"]["code"]["coding"][0]["code"] == match["standard_code"]]


def _shown(resource: Record) -> str:
    quantity = resource.get("valueQuantity")
    return f"{quantity['value']:g} {quantity['unit']}" if quantity else resource.get("valueString", "")


def _describe(r: Record) -> Dict[str, Any]:
    return {"id": r["id"], "test": r["resource"]["code"]["text"], "value": _shown(r["resource"]), "taken_at": r["resource"]["effectiveDateTime"],
            "message_id": r["message_key"], "goes_back_to": _shown(r["previous"][-1]) if r["previous"] else None}


async def described(record: PatientRecord, case: Record) -> List[Dict[str, Any]]:
    """An ended case's matches with the results each affected: those in the record now or, once it's undone, those that were taken back."""
    if case["state"] not in ENDED:
        return []
    return [{**m, "results": m["undone"]["results"] if m["undone"] else [_describe(r) for r in await _affected(record, case, m)]}
            for m in matches_of(case)]


async def undo(record: PatientRecord, store: DataStore, case: Record, local_code: str, by: str) -> Record:
    """Undo the match for a code. Safe to repeat: if it was cut short, the next call finishes it. Returns the case as it is afterwards."""
    if case["state"] not in ENDED:
        raise CantUndo("The case is still open. Wait until it has ended")
    async with record.lock([f"undo:{case['id']}"]):  # One at a time, and each sees what the one before did
        return await _undo(record, store, await store.find_one(CASES, {"id": case["id"]}) or case, local_code, by)


async def _undo(record: PatientRecord, store: DataStore, case: Record, local_code: str, by: str) -> Record:
    match = next((m for m in reversed(matches_of(case)) if m["local_code"] == local_code), None)
    if not match:
        raise CantUndo("This case has no match for that code")
    if match["undone"] and match["undone"]["finished"]:
        raise CantUndo("This was undone already")
    if not match["undone"]:
        # What will be taken back is saved first, so that the list survives if the app stops in the middle
        claim = {"local_code": local_code, "standard_code": match["standard_code"], "by": by, "at": now(), "finished": False,
                 "results": [_describe(r) for r in await _affected(record, case, match)]}
        case = await store.update_one(CASES, {"id": case["id"]}, {
            "undone": [*(case.get("undone") or []), claim], "matches": {k: v for k, v in case["matches"].items() if k != local_code}, "updated_at": now()})
        if not case:
            raise CantUndo("The case isn't kept any more")
    messages = {r["message_id"] for r in next(u for u in case["undone"] if _is(u, match))["results"]}
    async with record.lock([f"order:{case['order']}", *(f"control:{id}" for id in messages)]):  # As the lab feed does
        for r in await _affected(record, case, match):
            await record.take_back(r, message_key=f"undone:{uuid.uuid4().hex}")
        for id in messages:
            await record.store.update_one(MESSAGES, {"message_key": id}, {
                "message_key": f"undone:{uuid.uuid4().hex}", "status": "error", "ack_code": "AE",
                "error": f"OBX: unknown test code {local_code[:40]}, because its match was undone"})
    ids = {r["id"] for r in next(u for u in case["undone"] if _is(u, match))["results"]}
    await audit.undone(store, case, match, [r for r in await record.order(case["order"]) if r["id"] in ids], by)
    return await store.update_one(CASES, {"id": case["id"]}, {
        "undone": [{**u, "finished": True} if _is(u, match) else u for u in case["undone"]], "updated_at": now()})


def _is(undone: Record, match: Dict[str, Any]) -> bool:
    return (undone["local_code"], undone["standard_code"]) == (match["local_code"], match["standard_code"])
