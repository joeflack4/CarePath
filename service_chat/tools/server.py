"""
The MCP server with the chat's tools: what the record has and the prompt leaves out. All of them only read.

One server is made for one question, and it is bound to one patient when it is made. No tool has an argument that names a patient,
so the model can't choose one, and an argument that a tool doesn't declare is refused. The server runs inside the chat's own
process and listens nowhere.
"""
import json
import logging
import re
from typing import Any, Awaitable, Callable, Dict, List, NamedTuple, Optional
from urllib.parse import quote

from mcp.server import Server
from mcp.types import CallToolResult, ListToolsResult, TextContent, Tool

from service_chat.services.record_facts import PROMPT_PAST, PROMPT_RESULTS, PROMPT_TESTS, PROMPT_VISITS

logger = logging.getLogger(__name__)

# The most claims and documents that the DB API puts into a patient's summary. With that many, there may be more
SUMMARY_CLAIMS, SUMMARY_DOCUMENTS = 10, 20
DATE = r"\d{4}(?:-(?:0[1-9]|1[0-2])(?:-(?:0[1-9]|[12]\d|3[01]))?)?"
YEAR = r"\d{4}"
MOST_SKIPPED = 1000

Read = Callable[..., Awaitable[Any]]  # read(path, params=None): a GET on the DB API


class Spec(NamedTuple):
    description: str
    properties: Dict[str, Any]  # JSON Schema of the arguments
    required: tuple
    run: Callable[..., Awaitable[List[Any]]]  # (read, mrn, summary, **arguments) -> items, newest first


def _own(records: List[Dict[str, Any]], mrn: str) -> List[Dict[str, Any]]:
    """Only this patient's records, whatever the DB API sent, and without our database's own fields."""
    return [{k: v for k, v in r.items() if k not in ("_id", "patient_mrn")} for r in records if r.get("patient_mrn") == mrn]


async def _overview(read: Read, mrn: str) -> Dict[str, Any]:
    overview = await read(f"/patient-record/patients/{quote(mrn, safe='')}")
    if overview["patient"]["mrn"] != mrn:
        raise ValueError("The DB API answered about another patient")
    return overview


async def lab_history(read: Read, mrn: str, summary: Dict[str, Any], test: str) -> List[Any]:
    # Numbers, dates and our own names only, as in the prompt: no text that came with a lab message
    results = [result for found in (await _overview(read, mrn))["labs"] if found["name"] == test for result in found["results"]]
    return [{
        "date": r["at"][:10], **({"value": r["value"], "unit": r["unit"]} if r["value"] is not None else {"value": "a text result, not shown"}),
        "low": r["low"], "high": r["high"], **({"corrected": True} if r["corrected"] else {}),
    } for r in reversed(results)]


async def growth_history(read: Read, mrn: str, summary: Dict[str, Any], year: str = "") -> List[Any]:
    # What was measured at each visit, such as "Height 110.2 cm". Code makes these lines from numbers and our own names
    return [{"date": event["at"][:10], "measured": event["items"]} for event in (await _overview(read, mrn))["timeline"]
            if event["kind"] == "visit" and event["items"] and event["at"].startswith(year)]


async def visit_details(read: Read, mrn: str, summary: Dict[str, Any], date: str = "") -> List[Any]:
    visits = (await read(f"/patients/{quote(mrn, safe='')}/encounters"))["encounters"]
    have = {e.get("encounter_id") for e in summary.get("recent_encounters", [])[:PROMPT_VISITS]}  # Those are in the prompt already
    return [{k: v for k, v in visit.items() if k not in ("encounter_id", "provider_id") and v not in (None, [], "")}
            for visit in _own([v for v in visits if v.get("encounter_id") not in have], mrn) if str(visit.get("start", "")).startswith(date)]


async def claims(read: Read, mrn: str, summary: Dict[str, Any], year: str = "") -> List[Any]:
    found, skip = [], 0
    while True:  # A page at a time. The DB API has no other way to one patient's claims
        page = await read("/claims", {"patient_mrn": mrn, "skip": skip, "limit": 100})
        found += page["items"]
        skip += 100
        if skip >= min(page["total"], MOST_SKIPPED):
            break
    mine = [c for c in _own(found, mrn) if str(c.get("service_date", "")).startswith(year)]
    return sorted(mine, key=lambda c: str(c.get("service_date", "")), reverse=True)


async def older_documents(read: Read, mrn: str, summary: Dict[str, Any], skip: int = 0) -> List[Any]:
    documents = (await read(f"/patients/{quote(mrn, safe='')}/documents"))["documents"]
    have = {d.get("doc_id") for d in summary.get("documents", [])}
    return _own([d for d in documents if d.get("doc_id") not in have], mrn)[skip:]


def offered(summary: Dict[str, Any]) -> Dict[str, Spec]:
    """
    The tools that have something to add for this patient: those for which the prompt leaves something out. For a short record
    there are none, and then the model gets exactly what it gets without tools.
    """
    found: Dict[str, Spec] = {}
    tests = summary.get("recent_labs", [])
    more = [t["test"] for n, t in enumerate(tests) if n >= PROMPT_TESTS or t.get("in_record", len(t["results"])) > PROMPT_RESULTS]
    if more:
        found["lab_history"] = Spec(
            f"Every result of one lab test, newest first. The record above has only the newest {PROMPT_RESULTS} of each test.",
            {"test": {"type": "string", "enum": more}}, ("test",), lab_history)
    # The prompt lists earlier heights and weights, up to a number, and no earlier BMI
    if len(summary.get("heights_and_weights", [])) > 1:
        found["growth_history"] = Spec(
            f"Height, weight and BMI at each visit, newest first. The record above has no earlier BMI, and at most {PROMPT_PAST} days.",
            {"year": {"type": "string", "pattern": f"^{YEAR}$", "description": "Only this year, such as 2025"}}, (), growth_history)
    if max(len(summary.get("visits") or []), len(summary.get("recent_encounters", []))) > PROMPT_VISITS:
        found["visit_details"] = Spec(
            f"Notes, diagnoses, measurements and place of visits before the newest {PROMPT_VISITS}, newest first.",
            {"date": {"type": "string", "pattern": f"^{DATE}$", "description": "Only a year, month or day, such as 2025 or 2025-03"}},
            (), visit_details)
    if len(summary.get("recent_claims", [])) >= SUMMARY_CLAIMS:
        found["claims"] = Spec(
            f"Insurance claims, newest first. The record above has at most {SUMMARY_CLAIMS}.",
            {"year": {"type": "string", "pattern": f"^{YEAR}$", "description": "Only this year, such as 2025"}}, (), claims)
    if len(summary.get("documents", [])) >= SUMMARY_DOCUMENTS:
        found["older_documents"] = Spec(
            "The patient's documents that the record above doesn't have.",
            {"skip": {"type": "integer", "minimum": 0, "maximum": MOST_SKIPPED, "description": "How many to pass over, to see further ones"}},
            (), older_documents)
    return found


def _schema(spec: Spec) -> Dict[str, Any]:
    return {"type": "object", "properties": spec.properties, "required": list(spec.required), "additionalProperties": False}


def _valid(value: Any, rule: Dict[str, Any]) -> bool:
    if rule["type"] == "integer":
        return type(value) is int and rule["minimum"] <= value <= rule["maximum"]
    if not isinstance(value, str):
        return False
    return value in rule["enum"] if "enum" in rule else bool(re.fullmatch(rule["pattern"].strip("^$"), value))


def fitted(items: List[Any], characters: int) -> tuple:
    """(the result as text of at most this length, how many items it has). Whole items, the first ones first."""
    kept: List[Any] = []
    for item in items:
        if len(json.dumps([*kept, item], ensure_ascii=False)) > characters - 120:  # Room for the words around them
            break
        kept.append(item)
    text = json.dumps({"total": len(items), "shown": len(kept), "items": kept}, ensure_ascii=False)
    if items and not kept:  # The first one alone is too long
        cut = json.dumps(items[0], ensure_ascii=False)[:max(characters - 160, 0) // 2]  # Half, as quoting it makes it longer
        text = json.dumps({"total": len(items), "shown": 1, "cut_off": True, "start_of_first_item": cut}, ensure_ascii=False)
        return text[:characters], 1
    return text, len(kept)


def _result(text: str, status: str, arguments: Dict[str, Any], count: int = 0) -> CallToolResult:
    # What the chat log keeps is in structured_content: only arguments that passed the checks, and never the content
    return CallToolResult(content=[TextContent(type="text", text=text)], is_error=status != "ok",
                          structured_content={"status": status, "arguments": arguments, "count": count})


def build_server(read: Read, mrn: str, summary: Dict[str, Any], result_characters: int,
                 tools: Optional[Dict[str, Spec]] = None) -> Server:
    """A server for one question about one patient."""
    if not mrn:
        raise ValueError("The tools are for one patient")
    specs = offered(summary) if tools is None else tools

    async def on_list_tools(context, params) -> ListToolsResult:
        return ListToolsResult(tools=[Tool(name=name, description=spec.description, input_schema=_schema(spec))
                                      for name, spec in specs.items()])

    async def on_call_tool(context, params) -> CallToolResult:
        spec, arguments = specs.get(params.name), params.arguments or {}
        if spec is None:
            return _result("There is no such tool. The tools can only read this patient's record.", "refused", {})
        if (set(arguments) - set(spec.properties) or set(spec.required) - set(arguments)
                or not all(_valid(value, spec.properties[name]) for name, value in arguments.items())):
            return _result("The arguments don't fit this tool. It reads only this patient's record.", "refused", {})
        try:
            text, count = fitted(await spec.run(read, mrn, summary, **arguments), result_characters)
        except Exception as error:  # Only the kind: a message might quote the record
            logger.error("The tool %s failed: %s", params.name, type(error).__name__)
            return _result("The record couldn't be read.", "failed", arguments)
        return _result(text, "ok", arguments, count)

    return Server("carepath-record", version="1", on_list_tools=on_list_tools, on_call_tool=on_call_tool)
