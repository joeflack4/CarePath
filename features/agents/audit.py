"""
The audit trail of the clinic service agent, in FHIR R4: an AuditEvent for each change and each approval, a Provenance for each result.

It's apart from the logs and from the cases, which are dropped after a while. There is only code here to add to it and to read it, and nothing
else in the app may touch the collection (a test checks that). If an entry can't be written, the error isn't hidden: the case stops.
"""
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from features.patient_record.resources import Resource
from service_db_api.db.base import DataStore, DuplicateRecordError, Record

AUDIT = "agent_audit"
DICOM = "http://dicom.nema.org/resources/ontology/DCM"
OBJECT_ROLE = "http://terminology.hl7.org/CodeSystem/object-role"
OPERATION = "http://terminology.hl7.org/CodeSystem/v3-DataOperation"
PARTICIPANT = "http://terminology.hl7.org/CodeSystem/provenance-participant-type"
WORKED, FAILED = "0", "4"  # AuditEvent.outcome: success, and a minor failure (the action was refused, and may be tried again)
CREATE, UPDATE, EXECUTE = "C", "U", "E"  # AuditEvent.action

Case = Dict[str, Any]


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def _agent(case: Case) -> Resource:
    version = case.get("agent_version") or case["version"]
    return {"type": "Device", "identifier": {"system": "urn:carepath:agent", "value": f"clinic-service/{version}"},
            "display": f"Clinic service agent, version {version}, with the model {case['model']}"}


def _person(by: Optional[str]) -> Resource:
    """Who a person is can't be said: everybody signs in as the same demo admin. A visitor's id stays out of the resource."""
    return {"type": "Practitioner", "display": "A script that plays the admin" if by == "Script" else "The admin of the demo"}


def _known(kind: str, value: str) -> Resource:
    return {"identifier": {"system": f"urn:carepath:{kind}", "value": value}}


def approval_of(case: Case, tool: str, args: Dict[str, str]) -> Optional[Record]:
    """The approval behind a change, if a person was asked."""
    return next((s for s in reversed(case["steps"]) if s["kind"] == "approval" and s["approved"] and (s["tool"], s["args"]) == (tool, args)), None)


def _event(case: Case, code: str, display: str, action: str, by_person: bool, role: str, person: Resource, *, outcome: str = WORKED,
           why: Optional[str] = None, message_id: Optional[str] = None, details: Optional[Dict[str, str]] = None, changed: List[str] = ()) -> Resource:
    event: Resource = {
        "resourceType": "AuditEvent",
        "type": {"system": DICOM, "code": "110100", "display": "Application Activity"},
        "subtype": [{"system": "urn:carepath:agent-action", "code": code, "display": display}],
        "action": action, "recorded": _now(), "outcome": outcome,
        "agent": [
            {"role": [{"text": "Agent"}], "who": _agent(case), "requestor": not by_person},
            {"role": [{"text": role}], "who": person, "requestor": by_person},
        ],
        "source": {"site": "CarePath", "observer": {"display": "CarePath's server"}},
        "entity": [
            {"what": {"reference": f"Patient/{case['mrn']}"}, "role": {"system": OBJECT_ROLE, "code": "1", "display": "Patient"}},
            {"what": _known("case", case["id"]), "role": {"system": OBJECT_ROLE, "code": "20", "display": "Job"},
             "detail": [{"type": name, "valueString": value} for name, value in {"order": case["order"], **(details or {})}.items() if value]},
            *([{"what": _known("lab-message", message_id), "role": {"system": OBJECT_ROLE, "code": "3", "display": "Report"}}] if message_id else []),
            *({"what": {"reference": reference}, "role": {"system": OBJECT_ROLE, "code": "4", "display": "Domain Resource"}} for reference in changed),
        ],
    }
    return {**event, "outcomeDesc": why} if why else event


async def _add(store: DataStore, case: Case, resource: Resource, id: Optional[str] = None) -> None:
    id = id or uuid.uuid4().hex
    await store.insert(AUDIT, {"id": id, "case": case["id"], "visitor": case["visitor"], "at": resource["recorded"],
                               "kind": resource["resourceType"], "resource": {**resource, "id": id}})


async def decided(store: DataStore, case: Case, pending: Record, approve: bool, by: str) -> None:
    """A person approved or refused what the agent wanted to do."""
    args = pending["args"]
    checks = "; ".join(f"{e['check']}: {'yes' if e['ok'] else 'no'}. {e['detail']}" for e in pending["evidence"])
    await _add(store, case, _event(
        case, "approve" if approve else "refuse", "Approved" if approve else "Refused", EXECUTE, True, "Decided", _person(by),
        message_id=args.get("message_id"), details={"tool": pending["tool"], **_told(args), "evidence": checks}))


async def changed(store: DataStore, case: Case, tool: str, what: str, args: Dict[str, str], result: Dict[str, Any], results: List[Record]) -> None:
    """The agent changed something, or tried to. `results` are the ones in the record that came from it."""
    approval = approval_of(case, tool, args)
    problem = result.get("error") or (result.get("reason") if result.get("status") == "rejected" else None)
    await _add(store, case, _event(
        case, tool, what, CREATE, False, "Approved it" if approval else "Started the case", _person(approval["by"] if approval else None),
        outcome=FAILED if problem else WORKED, why=problem, message_id=args.get("message_id"), details=_told(args), changed=[_place(r) for r in results]))
    for r in results:
        await _add(store, case, _provenance(case, r, args["message_id"]))


async def undone(store: DataStore, case: Case, match: Record, results: List[Record], by: str) -> None:
    """A person undid a match. `results` as they are afterwards."""
    await _add(store, case, _event(
        case, "undo_code_match", "Undid a code match, and took back its results", UPDATE, True, "Undid it", _person(by), message_id=match["message_id"],
        details={"local_code": match["local_code"], "standard_code": match["standard_code"]}, changed=[_place(r) for r in results]))


async def checked(store: DataStore, case: Case, match: Record, days: int, finding: str, detail: str, results: List[Record], once: str) -> None:
    """
    A match was checked again, some time after it was approved. Nobody was there: the server did it, by fixed rules.

    `once` names the check. Writing it a second time adds nothing.
    """
    event = _event(case, "check_code_match", "Checked a code match again", EXECUTE, False, "Scheduled check", _person(None), why=detail,
                   message_id=match["message_id"], changed=[_place(r) for r in results],
                   details={"local_code": match["local_code"], "standard_code": match["standard_code"], "days_after": str(days), "finding": finding})
    server = {"type": "Device", "display": "CarePath's server, by fixed rules and without a model"}
    try:
        await _add(store, case, {**event, "agent": [{"role": [{"text": "Scheduled check"}], "who": server, "requestor": True}]},
                   id=uuid.uuid5(uuid.NAMESPACE_URL, f"urn:carepath:check:{once}").hex)
    except DuplicateRecordError:
        pass


def _told(args: Dict[str, str]) -> Dict[str, str]:
    """The details of a change. A note to the lab is kept with the case, so only that there was one."""
    return {name: args[name] for name in ("local_code", "standard_code", "reason") if name in args}


def _place(result: Record) -> str:
    return f"Observation/{result['id']}/_history/{result['version']}"


def _provenance(case: Case, result: Record, message_id: str) -> Resource:
    """Where one result came from: the lab's message, which the agent put through, and who approved what it needed."""
    approvals = [s for s in case["steps"] if s["kind"] == "approval" and s["approved"] and s["args"].get("message_id") == message_id]
    update = result["version"] > 1

    def role(code: str, display: str) -> Resource:
        return {"coding": [{"system": PARTICIPANT, "code": code, "display": display}]}
    return {
        "resourceType": "Provenance",
        "target": [{"reference": _place(result)}],
        "recorded": _now(),
        "activity": {"coding": [{"system": OPERATION, "code": "UPDATE" if update else "CREATE", "display": "revise" if update else "create"}]},
        "agent": [
            {"type": role("assembler", "Assembler"), "who": _agent(case)},
            {"type": role("author", "Author"), "who": {"type": "Organization", "display": "The lab that sent the message"}},
            *({"type": role("verifier", "Verifier"), "who": _person(s["by"])} for s in approvals[-1:]),
        ],
        "entity": [{"role": "source", "what": _known("lab-message", message_id)}],
    }


async def trail(store: DataStore, visitor: str, case_id: str) -> Resource:
    """What there is about one of a visitor's cases, oldest first, as a FHIR Bundle."""
    found = [r for r in await store.find(AUDIT, {"case": case_id}) if r["visitor"] == visitor]
    return {"resourceType": "Bundle", "type": "collection",
            "entry": [{"fullUrl": f"urn:uuid:{uuid.UUID(r['id'])}", "resource": r["resource"]} for r in sorted(found, key=lambda r: r["at"])]}
