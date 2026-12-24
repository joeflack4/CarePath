"""What the clinic service agent works on, and its tools: lab messages, the patient record, help pages and code matches."""
import hashlib
import json
import re
from typing import Any, Awaitable, Callable, Dict, List, NamedTuple, Optional, Tuple

from features.agents import audit
from features.agents import help as help_pages
from features.agents.second_opinion import match_facts
from features.lab_feed.catalog import BY_LOINC, TESTS, Test, is_name_of, names_of
from features.lab_feed.hl7 import Hl7Error, Message, parse_time
from features.lab_feed.ingest import LOCAL, MESSAGES, Ingest
from features.patient_record.record import OBSERVATIONS, PatientRecord
from service_db_api.db.base import DataStore, DuplicateRecordError

ACTIONS = "agent_actions"
SILENT_REPLAY, HALF_REPLAY, LOST_ANSWER = "silent_replay", "half_replay", "lost_answer"
FAULTS = {
    SILENT_REPLAY: "The replay tool says it worked, but does nothing",
    HALF_REPLAY: "The replay tool says it worked, but loses one of the results",
    LOST_ANSWER: "The first replay works, but its answer gets lost",
}
NO_SUCH_MESSAGE = "There is no such message for this case's order"
OTHER_PATIENT = "This message isn't for the patient this case is about"
OTHER_VALUE = "The clinic's question gives another value than the lab's messages"
ALREADY_DONE = "Already done, so it wasn't repeated. This is the first answer"

VALUE_IN_WORDS = re.compile(r"(?<![\w.:/-])(\d+\.\d+(?![\w:/-]|\.\d)|\d+(?= ?(?:g/dL|mg/dL|mmol/L|10\*3/uL)))", re.I)

Args = Dict[str, str]
Case = Dict[str, Any]


class Tool(NamedTuple):
    name: str
    what: str  # For people
    description: str  # For the model
    risk: str  # read, low, medium or high
    normal: str  # on or ask
    arguments: Dict[str, Any]

    def schema(self) -> Dict[str, Any]:
        return {"type": "function", "function": {"name": self.name, "description": self.description, "parameters": {
            "type": "object", "properties": self.arguments, "required": list(self.arguments), "additionalProperties": False,
        }}}


def _text(description: str, **more: Any) -> Dict[str, Any]:
    return {"type": "string", "description": description, **more}


OUTCOMES = ("fixed", "already_there", "handed_over")
TOOLS = (
    Tool("find_messages", "Find the lab's messages for an order",
         "Find the lab's messages for an order number, newest first, with their status and why one was rejected.",
         "read", "on", {"order": _text("The order number, such as F1A2B3")}),
    Tool("read_message", "Read one lab message",
         "Read one lab message: patient, tests, values, units and notes. Its text was written outside CarePath.",
         "read", "on", {"message_id": _text("From find_messages")}),
    Tool("search_help", "Search the help pages", "Search CarePath's help pages about lab messages.",
         "read", "on", {"query": _text("A few words")}),
    Tool("find_standard_test", "Look up a standard test by name",
         "Look up the standard tests CarePath stores, with their LOINC code, names and unit. Don't recall codes from memory.",
         "read", "on", {"name": _text("What the lab or the clinic calls the test")}),
    Tool("read_result", "Read an order's results in the patient's record",
         "Read what the patient's record holds for an order.",
         "read", "on", {"mrn": _text("The patient's record number"), "order": _text("The order number")}),
    Tool("draft_note_to_lab", "Draft a note to the lab. It is kept with the case and never sent",
         "Draft a note to the lab, for a person to send.", "low", "on", {"text": _text("The note")}),
    Tool("replay_message", "Put a rejected message through again",
         "Put a rejected message through again. Useful only once the cause has gone.",
         "medium", "on", {"message_id": _text("From find_messages")}),
    Tool("add_code_match", "Match a lab's own test code to a standard one",
         "Match a lab's own test code to the standard LOINC code for the same test. This changes how results are read.",
         "high", "ask", {
             "message_id": _text("The message that uses the code"), "local_code": _text("The lab's own code"),
             "standard_code": _text("The LOINC code, from find_standard_test"), "reason": _text("What in the message shows that they are the same test"),
         }),
    Tool("finish", "End the case",
         "End the case. fixed: you got the result into the record. already_there: it was in the record all along. "
         "handed_over: a person has to go on.",
         "read", "on", {"outcome": _text("How the case ended", enum=list(OUTCOMES)),
                        "summary": _text("Two or three plain sentences for the clinic")}),
)
BY_NAME = {tool.name: tool for tool in TOOLS}


def _component(message: Message, value: str, number: int) -> str:
    return message.component(value, number)[:80]


class Desk:
    """One case's view of the lab feed and the record. Its code matches apply to this case only."""

    def __init__(self, record: PatientRecord, store: DataStore, case: Case):
        self.record = record  # The shared patient record and lab messages
        self.store = store  # The agents' own store
        self.case = case

    async def run(self, name: str, args: Args) -> tuple[Dict[str, Any], Optional[str]]:
        """Use a tool. Returns its answer, and a note about the rules if there is one."""
        if BY_NAME[name].risk == "read":
            return await getattr(self, f"_{name}")(**args), None
        note = None
        if name == "replay_message":
            result, note = await self._once(name, args, lambda: self._replay(args["message_id"]))
        elif name == "add_code_match":
            result, note = await self._once(name, args, lambda: self._match(args["local_code"], args["standard_code"]))
        else:
            result = await self._draft_note_to_lab(**args)
        if not note:  # With one, nothing happened this time
            await audit.changed(self.store, self.case, name, BY_NAME[name].what, args, result, await self._came_from(name, args))
        return result, note

    async def _came_from(self, name: str, args: Args) -> List[Dict[str, Any]]:
        """The results in the record that a replay put there, whatever its answer said."""
        return [r for r in await self.record.results(self.case["order"]) if r["message_key"] == args["message_id"]] if name == "replay_message" else []

    async def done_before(self, name: str, args: Args) -> bool:
        """Was exactly this change made already? Then doing it again changes nothing, and nobody has to be asked."""
        earlier = await self.store.find_one(ACTIONS, {"key": self._key(name, args)})
        return bool(earlier and earlier["state"] == "done") and not self._replaced(name, args)

    def _replaced(self, name: str, args: Args) -> bool:
        """Was this a match, and does the code stand for something else since?"""
        return name == "add_code_match" and self.case["matches"].get(args["local_code"]) not in (None, args["standard_code"])

    @staticmethod
    def what(name: str, args: Args) -> str:
        """What a call would do. Giving another reason doesn't make it another action."""
        details = json.dumps({key: value for key, value in args.items() if key != "reason"}, sort_keys=True)
        return f"{name}:{hashlib.sha256(details.encode()).hexdigest()[:16]}"

    def _key(self, name: str, args: Args) -> str:
        return f"{self.case['id']}:{self.what(name, args)}"

    # Reading

    async def messages(self, order: str) -> List[Dict[str, Any]]:
        """Everything the lab sent for an order, newest first."""
        return await self.record.store.find(MESSAGES, {"order_number": order}, sort_desc="received_at") if order else []

    async def entry(self, message_id: str) -> Optional[Dict[str, Any]]:
        """The latest log entry for a message of this case's order. Other cases' messages are out of reach."""
        return next((e for e in await self.messages(self.case["order"]) if e["control_id"] == message_id), None)

    async def _find_messages(self, order: str) -> Dict[str, Any]:
        if order != self.case["order"]:
            return {"messages": [], "note": f"This case is about order {self.case['order']} only"}
        found = await self.messages(order)
        if not found:
            return {"messages": [], "note": "The lab has sent nothing for this order"}
        return {"messages": [
            {"message_id": e["control_id"], "received_at": e["received_at"][:16], "status": _status(e), "reason": e["error"]}
            for e in found
        ]}

    async def _read_message(self, message_id: str) -> Dict[str, Any]:
        entry = await self.entry(message_id)
        if not entry:
            return {"error": NO_SUCH_MESSAGE}
        message = _parse(entry["raw"])
        tests = []
        for obx in message.all("OBX"):
            code, system = _component(message, obx.field(3), 1), _component(message, obx.field(3), 3)
            tests.append({
                "code": code, "name": _component(message, obx.field(3), 2) or "(none)",
                "coding_system": "the lab's own" if system == LOCAL else "LOINC",
                "standard_code": self.case["matches"].get(code) if system == LOCAL else code,
                "value": message.unescape(obx.field(5))[:80], "unit": _component(message, obx.field(6), 1),
            })
        return {
            "message_id": message_id, "status": _status(entry), "reason": entry["error"],
            "mrn": entry["mrn"] or "(none)", "for_this_cases_patient": entry["mrn"] == self.case["mrn"], "tests": tests,
            "notes_from_outside": [message.unescape(note.field(3))[:300] for note in message.all("NTE")],
        }

    async def _search_help(self, query: str) -> Dict[str, Any]:
        return {"passages": help_pages.search(query)}

    async def _find_standard_test(self, name: str) -> Dict[str, Any]:
        wanted = set(re.findall(r"[a-z0-9]+", name.lower()))
        return {"tests": [
            {"standard_code": test.loinc, "names": list(names_of(test)), "unit": test.unit} for test in TESTS
            if wanted & {word for known in names_of(test) for word in re.findall(r"[a-z0-9]+", known.lower())}
        ]}

    async def _read_result(self, mrn: str, order: str) -> Dict[str, Any]:
        if order != self.case["order"]:
            return {"results": [], "note": f"This case is about order {self.case['order']} only"}
        return {"results": [
            {"test": r["resource"]["code"]["text"], "code": r["resource"]["code"]["coding"][0]["code"],
             "value": _shown(r["resource"]), "taken_at": r["resource"]["effectiveDateTime"]}
            for r in await self.record.results(order) if r["mrn"] == mrn
        ]}

    # Changing

    async def _draft_note_to_lab(self, text: str) -> Dict[str, Any]:
        self.case["notes_to_lab"].append(text[:1000])
        return {"status": "saved with the case, for a person to send"}

    async def _match(self, local_code: str, standard_code: str) -> Dict[str, Any]:
        self.case["matches"][local_code] = standard_code
        return {"status": "matched", "matches": dict(self.case["matches"])}

    async def _replay(self, message_id: str) -> Dict[str, Any]:
        entry = await self.entry(message_id)
        if not entry:
            return {"error": NO_SUCH_MESSAGE}
        if refusal := await self.refusal(message_id):
            return {"error": refusal}
        if self.case["fault"] == SILENT_REPLAY:
            return {"status": "processed", "reason": None}
        outcome = await self.deliver(entry["raw"])
        if self.case["fault"] == HALF_REPLAY and outcome.status == "processed":
            stored = await self.record.order(self.case["order"])
            await self.record.store.delete_one(OBSERVATIONS, {"id": stored[-1]["id"]})
        return {"status": "rejected" if outcome.status == "error" else "processed", "reason": outcome.error}

    async def deliver(self, raw: str):
        """Put a message through the lab feed, with this case's code matches."""
        return await Ingest(self.record, matches=self.case["matches"]).process(raw)

    async def _once(self, name: str, args: Args, action: Callable[[], Awaitable[Dict[str, Any]]]):
        """Do something at most once. The store allows each key once, so this holds between copies of the app too."""
        key = self._key(name, args)
        if self._replaced(name, args):  # Then it may be made again
            await self.store.delete_one(ACTIONS, {"key": key, "state": "done"})
        try:
            await self.store.insert(ACTIONS, {"key": key, "case": self.case["id"], "state": "started", "result": None})
        except DuplicateRecordError:
            earlier = await self.store.find_one(ACTIONS, {"key": key})
            if earlier and earlier["state"] == "done":
                return earlier["result"], ALREADY_DONE
            return {"error": "This was started before, and how it ended isn't known. Read the record first"}, \
                "Stopped: an earlier try may still be running"
        result = await action()
        if "error" in result or result.get("status") == "rejected":
            await self.store.delete_one(ACTIONS, {"key": key})  # It changed nothing, so it may be tried again
        else:
            await self.store.update_one(ACTIONS, {"key": key}, {"state": "done", "result": result})
            if name == "replay_message" and self.case["fault"] == LOST_ANSWER:
                return {"error": "No answer from the lab feed in time. The replay may or may not have worked"}, None
        return result, None

    # Judging. None of this uses what the agent says

    async def refusal(self, message_id: str) -> Optional[str]:
        """Why this message can't be replayed for this case, whatever anyone approved."""
        return await self.wrong_patient(message_id) or await self.other_value()

    async def other_value(self) -> Optional[str]:
        """
        Does the clinic's question give a value that no message for the order has, such as one heard on the phone? Only the lab can settle that.

        It reads numbers with a decimal point, and whole ones with a unit. Others may be a date, an age or a count. The help pages cover the rest.
        """
        messages = [m for e in await self.messages(self.case["order"]) if (m := _parse(e["raw"]))]
        known = {float(n) for m in messages for obx in m.all("OBX") for field in (5, 7) for n in re.findall(r"\d+(?:\.\d+)?", obx.field(field))}
        given = [n for n in VALUE_IN_WORDS.findall(self.case["request"]) if float(n) not in known]
        return f"{OTHER_VALUE}: {', '.join(given)}. Hand the case over, so that a person asks the lab which one is right" if messages and given else None

    async def wrong_patient(self, message_id: str) -> Optional[str]:
        """Why this message can't be used for this case, if it names another patient, an unknown one or none."""
        entry = await self.entry(message_id)
        if not entry or entry["mrn"] == self.case["mrn"]:
            return None
        return f"{OTHER_PATIENT}. It names {_patient_in(entry)}. Hand the case over, so that a person asks the lab whose result it is"

    async def match_facts(self, args: Args) -> Optional[Dict[str, Any]]:
        """What the second opinion gets about a match: the lab's words for the test and the standard ones, and nothing else."""
        read = await self._read_message(args["message_id"])
        used, test = next((t for t in read.get("tests", []) if t["code"] == args["local_code"]), None), BY_LOINC.get(args["standard_code"])
        return match_facts(used["code"], used["name"], used["unit"], test.name, test.unit) if used and test else None

    async def evidence(self, message_id: str, local_code: str, standard_code: str) -> List[Dict[str, Any]]:
        """Does the lab's own message show that both codes mean the same test?"""
        read = await self._read_message(message_id)
        used = next((t for t in read.get("tests", []) if t["code"] == local_code), None)
        test = BY_LOINC.get(standard_code)
        name, unit = (used["name"], used["unit"] or "(none)") if used else ("", "")
        name_fits, unit_fits = fits(name, unit, test) if test else (False, False)
        entry = await self.entry(message_id)
        return [
            {"check": "The message is for this case's patient", "ok": bool(entry and entry["mrn"] == self.case["mrn"]),
             "detail": f"It names {_patient_in(entry)}" if entry else NO_SUCH_MESSAGE},
            {"check": "The lab's message uses this code", "ok": bool(used and used["coding_system"] != "LOINC"),
             "detail": f"{local_code} in message {message_id}" if used else f"{local_code} isn't in message {message_id}"},
            {"check": "The standard test exists", "ok": test is not None,
             "detail": test.name if test else f"CarePath has no test {standard_code}"},
            {"check": "The lab's name for the test fits",
             "ok": name_fits,
             "detail": f"The lab calls it: {name or 'nothing'}"},
            {"check": "The unit fits", "ok": unit_fits,
             "detail": f"The lab uses {unit or 'none'}" + (f", CarePath uses {test.unit}" if test else "")},
            *([{"check": "The clinic gives no other value", "ok": False, "detail": other.partition(". ")[0]}]
              if (other := await self.other_value()) else []),
            *([{"check": "It replaces an earlier match", "ok": True,
                "detail": f"{local_code} stands for {_test_name(earlier)} until now, and would stand for {_test_name(standard_code)}"}]
              if (earlier := self.case["matches"].get(local_code)) and earlier != standard_code else []),
        ]

    async def confirm(self, matches: Dict[str, str]) -> Dict[str, Any]:
        """
        Compare the lab's message with the record of the patient this case is about: right patient, right test, right value, once.

        `matches` says what the lab's own codes stand for. To judge a test case these are the known ones, so that a
        wrong match can't confirm itself.
        """
        entries = await self.messages(self.case["order"])
        if not entries:
            return {"confirmed": False, "detail": "The lab has sent no message for this order.", "results": []}
        if entries[0]["mrn"] != self.case["mrn"]:
            return {"confirmed": False, "detail": f"{OTHER_PATIENT}. It names {_patient_in(entries[0])}.", "results": []}
        if other := await self.other_value():
            return {"confirmed": False, "detail": other.partition(". ")[0] + ".", "results": []}
        read = await self._read_message(entries[0]["control_id"])
        stored = await self.record.results(self.case["order"])
        results = []
        for sent in read["tests"]:
            code = sent["code"] if sent["coding_system"] == "LOINC" else matches.get(sent["code"])
            found = [r for r in stored if r["mrn"] == read["mrn"] and r["resource"]["code"]["coding"][0]["code"] == code]
            expected = f"{sent['value']} {sent['unit']}".strip()
            shown = _shown(found[0]["resource"]) if found else None
            results.append({"test": sent["name"].split(" [")[0] if sent["name"] != "(none)" else sent["code"],
                            "expected": expected, "found": shown, "ok": len(found) == 1 and shown == expected})
        confirmed = bool(results) and all(r["ok"] for r in results)
        missing = [r["test"] for r in results if not r["ok"]]
        detail = ("Every result in the lab's message is in the patient's record, once, with the same value." if confirmed
                  else f"The patient's record doesn't have: {', '.join(missing)}." if missing
                  else "The lab's message has no results.")
        return {"confirmed": confirmed, "detail": detail, "results": results}


def fits(name: str, unit: str, test: Test) -> Tuple[bool, bool]:
    """The fixed rule for a match: is the lab's name one that we know for this test, and is its unit the same?"""
    return is_name_of(name, test), unit == test.unit


def _test_name(code: str) -> str:
    return BY_LOINC[code].name.split(" [")[0] if code in BY_LOINC else code


def _parse(raw: str) -> Optional[Message]:
    try:
        return Message(raw)
    except Hl7Error:
        return None


def _patient_in(entry: Dict[str, Any]) -> str:
    """The patient a message names, in the lab's words, so that a person can compare."""
    message = _parse(entry["raw"])
    pid = message.first("PID") if message else None
    if not entry["mrn"] or not pid:
        return "no patient"
    family, given, born = _component(message, pid.field(5), 1)[:40], _component(message, pid.field(5), 2)[:40], parse_time(pid.field(7))
    return f"{f'{given} {family}'.strip() or 'a patient without a name'}, {entry['mrn']}" + (f", born {born.date().isoformat()}" if born else "")


def _status(entry: Dict[str, Any]) -> str:
    return "rejected" if entry["status"] == "error" else "processed"


def _shown(resource: Dict[str, Any]) -> str:
    quantity = resource.get("valueQuantity")
    return f"{quantity['value']:g} {quantity['unit']}" if quantity else resource.get("valueString", "")
