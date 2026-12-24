"""Undoing a code match: what is taken back, what stays, and who may do it. No real model is used here."""
import asyncio

import pytest

from features.agents.desk import Desk
from features.agents.runner import CASES
from features.agents.undo import CantUndo, described, undo
from features.lab_feed.ingest import MESSAGES, Ingest
from features.patient_record.overview import patient_overview
from features.patient_record.record import PatientRecord
from tests.test_agent_service import ServiceBench
from tests.test_agents import Bench

BENCHES = pytest.mark.parametrize("bench_of", [Bench, ServiceBench])


async def labs(bench, case):
    """What the patient's page shows of this order's tests."""
    tests = (await patient_overview(bench.record, case["mrn"]))["labs"]
    return {test["name"]: [r["value"] for r in test["results"]] for test in tests}


async def take_back(bench, case, code):
    return await undo(bench.record, bench.store, case, code, "You")


@BENCHES
def test_a_match_says_who_when_why_and_what_it_affected(bench_of):
    async def check():
        bench = bench_of()
        case = await bench.finish("hemoglobin-code")
        match, = await described(bench.record, case)
        assert (match["local_code"], match["standard_code"], match["test"], match["approved_by"]) == ("HGB", "718-7", "Hemoglobin", "Script")
        assert match["at"] and match["reason"] and all(e["ok"] for e in match["evidence"]) and match["undone"] is None
        assert [(r["test"], r["value"], r["goes_back_to"]) for r in match["results"]] == [("Hemoglobin", "13.1 g/dL", None)]
    asyncio.run(check())


@BENCHES
def test_undoing_takes_the_result_back_and_keeps_a_trace(bench_of):
    async def check():
        bench = bench_of()
        case = await bench.finish("hemoglobin-code")
        assert await labs(bench, case) == {"Hemoglobin": [13.1]}
        case = await take_back(bench, case, "HGB")
        assert await labs(bench, case) == {} and await bench.record.results(case["order"]) == []
        kept, = await bench.record.order(case["order"])  # Still there for whoever looks into it
        assert kept["resource"]["status"] == "entered-in-error" and kept["resource"]["valueQuantity"]["value"] == 13.1
        assert case["matches"] == {} and case["outcome"] == "fixed"  # How it ended isn't rewritten
        match, = await described(bench.record, case)
        assert match["undone"]["by"] == "You" and match["undone"]["finished"] and match["results"][0]["value"] == "13.1 g/dL"
        entry, = await bench.record.store.find(MESSAGES, {"order_number": case["order"], "status": "error"}, sort_desc="received_at", limit=1)
        assert "unknown test code HGB" in entry["error"]
        with pytest.raises(CantUndo, match="already"):
            await take_back(bench, case, "HGB")
        # The message can come through again, with the right match
        again = await Ingest(bench.record, matches={"HGB": "718-7"}).process(case["raw"])
        assert again.status == "processed" and await labs(bench, case) == {"Hemoglobin": [13.1]}
    asyncio.run(check())


def test_other_results_stay_and_those_of_other_cases_too():
    async def check():
        bench = Bench()
        one, two = await bench.finish("two-codes"), await bench.finish("platelet-code")
        await take_back(bench, one, "HGB")
        assert await labs(bench, one) == {"Hematocrit": [37], "Platelets": [260]}
        assert len(await bench.record.results(two["order"])) == 1
        left = [m for m in await described(bench.record, await bench.store.find_one(CASES, {"id": one["id"]})) if not m["undone"]]
        assert [m["local_code"] for m in left] == ["HT"] and [r["value"] for r in left[0]["results"]] == ["37 %"]
        # The other match of the same message can be undone too
        await take_back(bench, await bench.store.find_one(CASES, {"id": one["id"]}), "HT")
        assert await labs(bench, one) == {"Platelets": [260]}
    asyncio.run(check())


def test_a_corrected_result_goes_back_to_what_it_was():
    async def check():
        bench = Bench()
        case = await bench.start("hemoglobin-code")
        # The lab's first value came with the standard code. The message of the case is a correction
        first = case["raw"].replace("HGB^Hemoglobin^L", "718-7^Hemoglobin^LN").replace("|13.1|", "|9.9|").replace("LAB", "ONE")
        assert (await Ingest(bench.record).process(first)).status == "processed"
        entry = await bench.record.store.find_one(MESSAGES, {"status": "error"})
        await bench.record.store.update_one(MESSAGES, {"message_key": entry["message_key"]}, {"raw": case["raw"].replace("||||F|||", "||||C|||")})
        case = await bench.decide(case)
        match, = await described(bench.record, case)
        assert match["results"][0]["goes_back_to"] == "9.9 g/dL" and await labs(bench, case) == {"Hemoglobin": [13.1]}
        await take_back(bench, case, "HGB")
        assert await labs(bench, case) == {"Hemoglobin": [9.9]}
        result, = await bench.record.results(case["order"])
        assert result["resource"]["interpretation"][0]["coding"][0]["code"] == "L"
    asyncio.run(check())


def test_an_undo_that_was_cut_short_can_be_finished(monkeypatch):
    async def check():
        bench = Bench()
        case, real = await bench.finish("hemoglobin-code"), PatientRecord.take_back

        async def fails(*args, **more):
            raise ConnectionError
        monkeypatch.setattr(PatientRecord, "take_back", fails)
        with pytest.raises(ConnectionError):
            await take_back(bench, case, "HGB")
        monkeypatch.setattr(PatientRecord, "take_back", real)
        case = await bench.store.find_one(CASES, {"id": case["id"]})
        assert not case["undone"][0]["finished"] and await labs(bench, case) == {"Hemoglobin": [13.1]}
        case = await take_back(bench, case, "HGB")
        assert len(case["undone"]) == 1 and case["undone"][0]["finished"] and await labs(bench, case) == {}
    asyncio.run(check())


def test_two_at_once_and_open_cases_are_refused():
    async def check():
        bench = Bench()
        with pytest.raises(CantUndo, match="open"):
            await take_back(bench, await bench.start("hemoglobin-code"), "HGB")
        case = await bench.finish("hemoglobin-code")
        found = await asyncio.gather(*(take_back(bench, dict(case), "HGB") for _ in range(3)), return_exceptions=True)
        assert sum(isinstance(f, CantUndo) for f in found) == 2
        with pytest.raises(CantUndo, match="no match"):
            await take_back(bench, await bench.finish("already-there"), "HGB")
    asyncio.run(check())


def test_a_match_without_a_question_says_so_and_keeps_its_evidence():
    async def check():
        bench = Bench(add_code_match="on")
        match, = await described(bench.record, await bench.finish("hemoglobin-code"))
        assert match["approved_by"] is None and match["evidence"]
    asyncio.run(check())


def test_the_agent_does_not_take_what_was_taken_back_for_a_result():
    async def check():
        bench = Bench()
        case = await take_back(bench, await bench.finish("hemoglobin-code"), "HGB")
        desk = Desk(bench.record, bench.store, case)
        assert (await desk.run("read_result", {"mrn": case["mrn"], "order": case["order"]}))[0]["results"] == []
        assert not (await desk.confirm({"HGB": "718-7"}))["confirmed"]
    asyncio.run(check())


def test_through_the_api(combined_client):
    from tests.conftest import sign_in
    sign_in(combined_client, prefix="/api")
    case = combined_client.post("/api/agents/cases", json={"scenario": "hemoglobin-code"}).json()
    address = f"/api/agents/cases/{case['id']}"
    assert combined_client.post(f"{address}/undo-match", json={"local_code": "HGB"}).status_code == 409
    done = combined_client.post(f"{address}/decision", json={"action_id": case["pending"]["id"], "approve": True}).json()
    assert done["code_matches"][0]["approved_by"] == "You" and len(done["code_matches"][0]["results"]) == 1
    undone = combined_client.post(f"{address}/undo-match", json={"local_code": "HGB"}).json()
    assert undone["code_matches"][0]["undone"]["by"] == "You" and "undone" not in undone
    assert combined_client.get(address).json() == undone
    assert combined_client.post(f"{address}/undo-match", json={"local_code": "HGB"}).json()["detail"] == "This was undone already."
    combined_client.cookies.delete("carepath_visitor")  # Somebody else
    assert combined_client.post(f"{address}/undo-match", json={"local_code": "HGB"}).status_code == 404

