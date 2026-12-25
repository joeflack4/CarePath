"""Patients' inboxes and the admin's queue. Both stay inside the app: there is no code here that sends anything anywhere."""
import logging
import statistics
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from service_db_api.db.base import DataStore, DuplicateRecordError, Record

INBOX, QUEUE, DECISIONS = "agent_inbox", "agent_queue", "agent_decisions"
logger = logging.getLogger(__name__)

URGENCY = {"urgent": 0, "soon": 1, "routine": 2}
KEEP = 1000  # Of each, for all visitors together
STUCK_AFTER = timedelta(minutes=3)  # A case that has been running for longer died with the app

QUICK = 5  # Seconds. Nobody reads the evidence in less


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


async def _trim(store: DataStore, collection: str, field: str, finished: Record) -> None:
    """Keep the newest. What is finished goes first, so that a visitor's open items outlast others' old ones."""
    too_many = await store.count(collection) - KEEP
    if too_many <= KEEP // 10:  # Not at every message, because this reads them all
        return
    found = await store.find(collection, sort_desc=field)
    done, waiting = [r for r in found if finished.items() <= r.items()], [r for r in found if not finished.items() <= r.items()]
    for old in [*reversed(done), *reversed(waiting)][:too_many]:
        await store.delete_one(collection, {"id": old["id"]})


# Inbox

async def tell_patient(store: DataStore, visitor: str, mrn: str, title: str, text: str, written_by: str, ref: str) -> None:
    """Put a message in a patient's inbox, once for each `ref`."""
    try:
        await store.insert(INBOX, {
            "id": uuid.uuid4().hex, "ref": f"{visitor}:{ref}", "visitor": visitor, "mrn": mrn, "title": title, "text": text,
            "at": now(), "read": False, "written_by": written_by,
        })
    except DuplicateRecordError:
        return  # Told already
    await _trim(store, INBOX, "at", {"read": True})


async def inbox(store: DataStore, visitor: str, mrn: str) -> Dict[str, Any]:
    found = await store.find(INBOX, {"visitor": visitor, "mrn": mrn}, sort_desc="at", limit=50)
    return {"items": [{k: m[k] for k in ("id", "title", "text", "at", "read", "written_by")} for m in found],
            "unread": sum(not m["read"] for m in found)}


async def mark_read(store: DataStore, visitor: str, mrn: str, id: str) -> bool:
    return await store.update_one(INBOX, {"id": id, "visitor": visitor, "mrn": mrn}, {"read": True}) is not None


# Queue

def _item(kind: str, details: Record) -> Record:
    return {"kind": kind, "urgency": "soon", "mrn": None, "patient_name": None, "case_id": None, "review": None, "own": None, "to": None, "test": None,
            "check": None, "state": "open", "resolution": None, **details}


async def ask_unless_changed(store: DataStore, visitor: str, kind: str, ref: str, seen: Optional[Record], **details: Any) -> bool:
    """
    As ask_person, but only if the item is still as the caller read it: not there (`seen` is None), or in the same state.

    False: it changed meanwhile, and nothing was written.
    """
    key, item = f"{visitor}:{ref}", _item(kind, details)
    if seen:
        return await store.update_one(QUEUE, {"key": key, "state": seen["state"]}, item) is not None
    try:
        await store.insert(QUEUE, {"id": uuid.uuid4().hex, "key": key, "visitor": visitor, "created_at": now(), **item})
    except DuplicateRecordError:
        return False
    await _trim(store, QUEUE, "created_at", {"state": "closed"})
    return True


async def ask_person(store: DataStore, visitor: str, kind: str, ref: str, **details: Any) -> str:
    """Add something to the admin's queue, or bring what is there for the same `ref` up to date. Returns its id."""
    key, item = f"{visitor}:{ref}", _item(kind, details)
    changed = await store.update_one(QUEUE, {"key": key}, item)
    if changed:
        return changed["id"]
    id = uuid.uuid4().hex
    try:
        await store.insert(QUEUE, {"id": id, "key": key, "visitor": visitor, "created_at": now(), **item})
    except DuplicateRecordError:  # Added at the same moment
        return (await store.update_one(QUEUE, {"key": key}, item))["id"]
    await _trim(store, QUEUE, "created_at", {"state": "closed"})
    return id


async def add_draft(store: DataStore, visitor: str, id: str, review: Record) -> None:
    """Add a model's words to an item, unless a person was quicker."""
    await store.update_one(QUEUE, {"id": id, "visitor": visitor, "state": "open"}, {"review": review})


async def keep_own_words(store: DataStore, visitor: str, id: str, own: Optional[Record]) -> bool:
    """Words that a person wrote for the patient and that passed the checks. None: the last ones didn't."""
    return await store.update_one(QUEUE, {"id": id, "visitor": visitor, "state": "open"}, {"own": own}) is not None


async def reopen(store: DataStore, visitor: str, id: str) -> None:
    await store.update_one(QUEUE, {"id": id, "visitor": visitor}, {"state": "open", "resolution": None})


async def close(store: DataStore, visitor: str, id: str, resolution: str) -> Optional[Record]:
    """Close an open item. Only one caller gets it."""
    return await store.update_one(QUEUE, {"id": id, "visitor": visitor, "state": "open"},
                                  {"state": "closed", "resolution": resolution})


async def close_ref(store: DataStore, visitor: str, ref: str, resolution: str) -> None:
    await store.update_one(QUEUE, {"key": f"{visitor}:{ref}", "state": "open"}, {"state": "closed", "resolution": resolution})


async def link_case(store: DataStore, visitor: str, id: str, case_id: str, resolution: str) -> None:
    await store.update_one(QUEUE, {"id": id, "visitor": visitor, "state": "closed"}, {"case_id": case_id, "resolution": resolution})


async def queue(store: DataStore, visitor: str) -> Dict[str, Any]:
    found = await store.find(QUEUE, {"visitor": visitor}, sort_desc="created_at", limit=100)
    for item in found:
        if item["kind"] == "approval" and item["state"] == "open" and not await _still_waits(store, item["case_id"]):
            item.update(state="closed", resolution="This case no longer waits for an answer")
            await close(store, visitor, item["id"], item["resolution"])
        if item["kind"] == "check" and item["state"] == "open" and (over := await _check_is_over(store, item)):
            item.update(state="closed", resolution=over)
            await close(store, visitor, item["id"], over)
    waiting = sorted((i for i in found if i["state"] == "open"), key=lambda i: (URGENCY[i["urgency"]], i["created_at"]))
    items: List[Record] = [*waiting, *(i for i in found if i["state"] == "closed")]
    return {"items": [{k: v for k, v in i.items() if k not in ("_id", "key", "visitor")} for i in items], "open": len(waiting),
            "decisions": await habits(store, visitor)}


# How a person decides

async def note_decision(store: DataStore, visitor: str, kind: str, asked_at: str, approved: bool) -> None:
    """Remember how long a person took. The decision itself has been made already, so a failure here changes nothing."""
    try:
        seconds = (datetime.now(timezone.utc) - datetime.fromisoformat(asked_at)).total_seconds()
        await store.insert(DECISIONS, {"id": uuid.uuid4().hex, "visitor": visitor, "kind": kind, "approved": approved,
                                       "seconds": round(max(seconds, 0), 1), "at": now()})
        await _trim(store, DECISIONS, "at", {})
    except Exception as error:
        logger.warning("A decision could not be counted: %s", type(error).__name__)


async def habits(store: DataStore, visitor: str) -> Dict[str, Any]:
    """This visitor's last 100 decisions: how fast, how many were a no, and how many yeses came too quickly to have read anything."""
    found = await store.find(DECISIONS, {"visitor": visitor}, sort_desc="at", limit=100)
    return {"count": len(found), "refused": sum(not d["approved"] for d in found), "quick_seconds": QUICK,
            "too_quick": sum(d["approved"] and d["seconds"] < QUICK for d in found),
            "median_seconds": round(statistics.median(d["seconds"] for d in found), 1) if found else None}


async def _still_waits(store: DataStore, case_id: str) -> bool:
    """A case may have been dropped as too old, or have died with the app after its approval."""
    case = await store.find_one("agent_cases", {"id": case_id})
    if not case or case["state"] in ("done", "stopped"):
        return False
    return case["state"] == "waiting" or datetime.now(timezone.utc) - datetime.fromisoformat(case["updated_at"]) < STUCK_AFTER


async def _check_is_over(store: DataStore, item: Record) -> Optional[str]:
    """Why there is nothing left to do about a match that was found to look wrong, if so."""
    case = await store.find_one("agent_cases", {"id": item["case_id"]})
    if not case:
        return "The case isn't kept any more, so the match can't be undone"
    codes = (item["check"]["local_code"], item["check"]["standard_code"])
    if any(u["finished"] and (u["local_code"], u["standard_code"]) == codes for u in case.get("undone") or []):
        return "The match was undone"
    return None


async def follow_case(store: DataStore, case: Record) -> None:
    """Keep the queue in step with a case of the clinic service agent."""
    ref, about = f"case:{case['id']}", {"mrn": case["mrn"], "patient_name": case["patient_name"], "case_id": case["id"]}
    if case["state"] == "waiting":
        latest = await store.find_one("agent_cases", {"id": case["id"]})
        if not latest or latest["state"] != "waiting":
            return  # Decided meanwhile
        args = case["pending"]["args"]
        reason = f"It wants to match the lab's code {args['local_code']} to {args['standard_code']}." \
            if case["pending"]["tool"] == "add_code_match" else "One of its tools is set to ask."
        await ask_person(store, case["visitor"], "approval", ref, title=case["title"], reason=reason, **about)
    elif case["false_success"]:
        await ask_person(store, case["visitor"], "handover", ref, title=case["title"],
                         reason=f"The agent said it was fixed, but it isn't. {case['confirmation']['detail']}", **about)
    elif case["state"] == "stopped" or case["outcome"] == "handed_over":
        await ask_person(store, case["visitor"], "handover", ref, title=case["title"], reason=case["summary"], **about)
    else:
        await close_ref(store, case["visitor"], ref, "The agent finished the case, and the record was checked")
