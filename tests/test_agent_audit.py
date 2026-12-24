"""The agent's audit trail in FHIR: what is in it, that both loops write it, and that nothing takes from it. No real model is used here."""
import asyncio
import re
from datetime import datetime
from pathlib import Path

import pytest

from features.agents import audit
from features.agents.runner import CASES
from features.agents.undo import undo
from tests.conftest import sign_in
from tests.test_agent_service import ServiceBench
from tests.test_agents import Bench

ROOT = Path(__file__).parent.parent
BENCHES = pytest.mark.parametrize("bench_of", [Bench, ServiceBench])


async def trail(bench, case, visitor="me"):
    return [entry["resource"] for entry in (await audit.trail(bench.store, visitor, case["id"]))["entry"]]


def codes(found):
    return [r["subtype"][0]["code"] if r["resourceType"] == "AuditEvent" else "Provenance" for r in found]


def check_shape(resource):
    """What FHIR R4 requires of the two resources, as far as we use them. It isn't the official validator."""
    datetime.fromisoformat(resource["recorded"])
    assert re.fullmatch(r"[A-Za-z0-9.-]{1,64}", resource["id"])
    if resource["resourceType"] == "AuditEvent":
        assert resource["type"]["code"] and resource["action"] in "CRUDE" and resource["outcome"] in ("0", "4", "8", "12")
        assert sum(a["requestor"] for a in resource["agent"]) == 1 and resource["source"]["observer"]
        people = [a["who"] for a in resource["agent"]]
        assert all(d["type"] and d["valueString"] for e in resource["entity"] for d in e.get("detail", []))
    else:
        assert resource["target"] and all(a["who"] for a in resource["agent"]) and all(e["role"] == "source" and e["what"] for e in resource["entity"])
        people = [a["who"] for a in resource["agent"]]
    # The types that R4 allows there
    assert {who["type"] for who in people} <= {"PractitionerRole", "Practitioner", "Organization", "Device", "Patient", "RelatedPerson"}


@BENCHES
def test_each_change_and_approval_is_there_with_both_names(bench_of):
    async def check():
        bench = bench_of()
        case = await bench.finish("hemoglobin-code")
        found = await trail(bench, case)
        assert codes(found) == ["approve", "add_code_match", "replay_message", "Provenance"]
        for resource in found:
            check_shape(resource)
            shown = [a["who"]["display"] for a in resource["agent"]]
            assert any("Clinic service agent" in s for s in shown) and any("plays the admin" in s for s in shown) or resource is found[2]
        approval, match, replay, origin = found
        assert [a["requestor"] for a in approval["agent"]] == [False, True] and [a["requestor"] for a in match["agent"]] == [True, False]
        told = {d["type"]: d["valueString"] for d in approval["entity"][1]["detail"]}
        assert told["local_code"] == "HGB" and told["standard_code"] == "718-7" and "The unit fits: yes" in told["evidence"]
        result, = await bench.record.results(case["order"])
        place = f"Observation/{result['id']}/_history/1"
        assert origin["target"] == [{"reference": place}] and place in str(replay["entity"])
        assert [a["type"]["coding"][0]["code"] for a in origin["agent"]] == ["assembler", "author", "verifier"]
    asyncio.run(check())


def test_a_refusal_and_a_failed_change_are_there_too():
    async def check():
        bench = Bench()
        case = await bench.decide(await bench.start("hemoglobin-code"), False)
        assert codes(await trail(bench, case)) == ["refuse"]
        # A replay that is rejected again, and the note
        order = bench.runner._desk({**case, "id": "other"})
        id = (await order.messages(case["order"]))[0]["control_id"]
        await order.run("replay_message", {"message_id": id})
        await order.run("draft_note_to_lab", {"text": "Please send it again"})
        failed, note = await trail(bench, {"id": "other"})
        assert failed["outcome"] == "4" and "unknown test code" in failed["outcomeDesc"] and note["outcome"] == "0"
        assert "Please send" not in str(note)
    asyncio.run(check())


def test_a_repeated_change_is_there_once_and_a_lost_answer_does_not_hide_a_result():
    async def check():
        bench = Bench()
        case = await bench.finish("lost-answer")
        found = await trail(bench, case)
        assert codes(found).count("Provenance") == 1
        half = await bench.finish("half-replay")
        assert codes(await trail(bench, half)).count("Provenance") == 1  # The tool said two. One is in the record
    asyncio.run(check())


def test_an_undo_is_there():
    async def check():
        bench = Bench()
        case = await bench.finish("hemoglobin-code")
        await undo(bench.record, bench.store, case, "HGB", "You")
        last = (await trail(bench, case))[-1]
        check_shape(last)
        assert last["subtype"][0]["code"] == "undo_code_match" and last["action"] == "U" and "/_history/2" in str(last["entity"])
    asyncio.run(check())


def test_a_change_that_can_not_be_recorded_is_not_hidden(monkeypatch):
    async def check():
        async def fails(*args):
            raise ConnectionError
        bench = Bench(add_code_match="on")
        monkeypatch.setattr(audit, "_add", fails)
        case = await bench.start("hemoglobin-code")
        assert case["state"] == "stopped" and case["summary"] == "Something went wrong in the app."
        assert await bench.record.order(case["order"]) == []
    asyncio.run(check())


def test_the_trail_outlasts_the_case_and_is_for_its_visitor_only(combined_client):
    sign_in(combined_client, prefix="/api")
    case = combined_client.post("/api/agents/cases", json={"scenario": "hemoglobin-code"}).json()
    address = f"/api/agents/cases/{case['id']}/audit"
    assert combined_client.get(address).json()["entry"] == []  # Nothing was changed or decided yet
    combined_client.post(f"/api/agents/cases/{case['id']}/decision", json={"action_id": case["pending"]["id"], "approve": True})
    answer = combined_client.get(address)
    assert answer.headers["content-type"].startswith("application/fhir+json") and len(answer.json()["entry"]) == 4
    visitor = combined_client.cookies.get("carepath_visitor")
    assert visitor not in answer.text
    store = combined_client.app.state.agents.store
    asyncio.run(store.delete_one(CASES, {"id": case["id"]}))
    assert len(combined_client.get(address).json()["entry"]) == 4
    combined_client.cookies.delete("carepath_visitor")
    assert combined_client.get(address).status_code == 404


def test_nothing_can_take_from_the_trail_or_change_it():
    """Only audit.py uses the collection, and it only inserts and reads."""
    text = (ROOT / "features/agents/audit.py").read_text()
    assert set(re.findall(r"store\.(\w+)\(", text)) == {"insert", "find"}
    allowed = {"features/agents/audit.py", "service_db_api/db/base.py", "scripts/copy_to_uat.py"}  # Its name, its indexes, and UAT's copy
    using = {str(path.relative_to(ROOT)) for folder in ("features", "service_db_api", "service_chat", "service_combined", "scripts", "carepath_common")
             for path in (ROOT / folder).rglob("*.py") if re.search(r"agent_audit|\bAUDIT\b", path.read_text(encoding="utf-8"))}
    assert using == allowed
