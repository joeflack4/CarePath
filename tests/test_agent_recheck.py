"""The later check of code matches: when it happens, what it finds, and who may start it. The clock is a value. No real model is used here."""
import asyncio
import json
import re
from datetime import datetime, timedelta, timezone

import pytest

from features import agents
from features.agents import audit, messages, recheck
from features.agents.model import Call, Reply
from features.agents.runner import CASES
from features.agents.undo import undo
from features.experiments import AUDIENCE as OTHER_AUDIENCE
from features.lab_feed import catalog
from features.lab_feed.ingest import MESSAGES, Ingest
from features.lab_feed.synthetic import generate_feed
from features.patient_record.record import OBSERVATIONS
from carepath_common.github_proof import HEADER
from scripts import check_matches as script
from tests.conftest import sign_in
from tests.test_agent_service import ServiceBench
from tests.test_agents import Bench, Lines
from tests.test_experiments import OTHER_KEY, github, token  # noqa: F401  (a fixture)

HGB = "718-7"
OURS = "joeflack4/CarePath/.github/workflows/match-check.yml@refs/heads/main"


def later(days):
    return datetime.now(timezone.utc) + timedelta(days=days, minutes=1)


async def check(bench, days):
    return await recheck.check_matches(bench.record, bench.store, later(days))


async def items(bench):
    return [i for i in (await messages.queue(bench.store, "me"))["items"] if i["kind"] == "check"]


async def checks_in_trail(bench, case):
    found = (await audit.trail(bench.store, "me", case["id"]))["entry"]
    return [e["resource"] for e in found if e["resource"].get("subtype", [{}])[0].get("code") == "check_code_match"]


async def an_earlier_result(bench, case, value):
    """The patient had this test before, a month ago by the lab's own standard code."""
    then = (datetime.now(timezone.utc) - timedelta(days=30)).strftime("%Y%m%d%H%M%S")
    message = case["raw"].replace("HGB^Hemoglobin^L", f"{HGB}^Hemoglobin^LN").replace("|13.1|", f"|{value}|").replace("LAB", "OLD")
    parts = [segment.split("|") for segment in message.split("\r")]
    for fields in parts:
        if fields[0] == "OBR":
            fields[3], fields[7] = "F000000", then
        if fields[0] == "OBX":
            fields[14] = then
    assert (await Ingest(bench.record).process("\r".join("|".join(f) for f in parts))).status == "processed"


def found(**counts):
    return {"checked": 0, "looks_wrong": 0, "no_problem_found": 0, "no_result": 0, "still_open": 0, "left": 0, "failed": 0, "failed_before": 0, **counts}


@pytest.mark.parametrize("bench_of", [Bench, ServiceBench])
def test_checked_on_day_7_and_day_30_and_not_before(bench_of):
    async def run():
        bench = bench_of()
        case = await bench.finish("hemoglobin-code")
        await an_earlier_result(bench, case, 12.8)
        before = await bench.record.store.find(OBSERVATIONS)
        assert await check(bench, 6) == found()
        assert await check(bench, 7) == found(checked=1, no_problem_found=1)
        assert await check(bench, 8) == found()  # A second run does nothing
        assert await check(bench, 30) == found(checked=1, no_problem_found=1)
        assert await check(bench, 400) == found()
        assert await items(bench) == []
        first, second = await checks_in_trail(bench, case)
        assert "look like it" in first["outcomeDesc"] and "without a model" in first["agent"][0]["who"]["display"]
        assert [d["valueString"] for e in (first, second) for d in e["entity"][1]["detail"] if d["type"] == "days_after"] == ["7", "30"]
        assert await bench.record.store.find(OBSERVATIONS) == before  # The record is as it was
    asyncio.run(run())


def test_missed_days_are_caught_up_once():
    async def run():
        bench = Bench()
        case = await bench.finish("hemoglobin-code")
        assert await check(bench, 45) == found(checked=1, no_problem_found=1)  # Both days, in one look
        assert await check(bench, 45) == found()
        event, = await checks_in_trail(bench, case)
        assert "no other result" in event["outcomeDesc"]
    asyncio.run(run())


def test_a_urine_test_approved_as_a_blood_test_is_found():
    """The name and unit fit, so only the value can show it. This needs nothing changed: a person just has to approve a wrong match."""
    async def run():
        bench = Bench()
        case = await bench.start("urine-code")
        while case["state"] == "waiting":
            case = await bench.decide(case)
        assert await check(bench, 7) == found(checked=1, looks_wrong=1)
        assert "Glucose 14 mg/dL is far outside" in (await items(bench))[0]["reason"]
    asyncio.run(run())


def test_what_can_be_found_after_a_restart():
    """Version 1 lets a person approve a match whose name doesn't fit. The case's copy of the message is enough to show it."""
    class Guesses(Lines):
        async def reply(self, messages, tools):
            if len(messages) == 2:  # Only the request so far, which names the order
                return Reply("", [Call("c0", "find_messages", json.dumps({"order": re.search(r"F[0-9A-F]{6}", messages[1]["content"])[0]}))])
            return await super().reply(messages, tools)

    async def run():
        def match(read):
            return ("add_code_match", {"message_id": read["message_id"], "local_code": "ZQ7", "standard_code": HGB, "reason": "A guess"})
        bench = Bench(Guesses(lambda got: ("read_message", {"message_id": got["messages"][0]["message_id"]}), match,
                              ("finish", {"outcome": "handed_over", "summary": "Matched it."})))
        case = await bench.decide(await bench.start("no-name", version=1))
        assert case["state"] == "done" and case["matches"] == {"ZQ7": HGB}
        for collection in (OBSERVATIONS, MESSAGES):
            while await bench.record.store.delete_one(collection, {}):
                pass
        assert await check(bench, 7) == found(checked=1, looks_wrong=1)
        assert "name for the test fits: no" in (await items(bench))[0]["reason"]
    asyncio.run(run())


def test_two_checks_at_once_make_one_item():
    async def run():
        bench = Bench()
        case = await bench.finish("hemoglobin-code")
        await an_earlier_result(bench, case, 9.1)
        both = await asyncio.gather(check(bench, 7), check(bench, 7))
        assert sum(c["checked"] for c in both) == 1 and len(await items(bench)) == 1 and len(await checks_in_trail(bench, case)) == 1
    asyncio.run(run())


def test_an_undone_match_is_left_alone():
    async def run():
        bench = Bench()
        case = await bench.finish("hemoglobin-code")
        await undo(bench.record, bench.store, case, "HGB", "You")
        assert await check(bench, 30) == found()
    asyncio.run(run())


def test_a_case_that_has_not_ended_waits():
    async def run():
        bench = Bench()
        case = await bench.finish("hemoglobin-code")
        await bench.store.update_one(CASES, {"id": case["id"]}, {"state": "waiting"})
        assert await check(bench, 8) == found(still_open=1)
        await bench.store.update_one(CASES, {"id": case["id"]}, {"state": "done"})
        assert await check(bench, 9) == found(checked=1, no_problem_found=1)
    asyncio.run(run())


def test_values_unlike_the_patients_other_results_go_to_the_queue_once():
    async def run():
        bench = Bench()
        case = await bench.finish("hemoglobin-code")
        await an_earlier_result(bench, case, 9.1)
        assert await check(bench, 7) == found(checked=1, looks_wrong=1)
        item, = await items(bench)
        assert item["case_id"] == case["id"] and item["state"] == "open" and "big change from 9.1" in item["reason"]
        assert await check(bench, 7) == found()
        assert await check(bench, 30) == found(checked=1, looks_wrong=1)
        assert len(await items(bench)) == 1
        assert len(await checks_in_trail(bench, case)) == 2
    asyncio.run(run())


def test_a_closed_item_stays_closed_unless_there_is_a_new_reason(monkeypatch):
    async def run():
        bench = Bench()
        case = await bench.finish("hemoglobin-code")
        await an_earlier_result(bench, case, 9.1)
        await check(bench, 7)
        item, = await items(bench)
        await messages.close(bench.store, "me", item["id"], "Marked as done")
        await check(bench, 30)
        assert (await items(bench))[0]["state"] == "closed"
        # The same match, checked again for the first time, after the rules changed
        for days in recheck.DAYS:
            await bench.store.delete_one("agent_actions", {"key": f"{case['id']}:check:HGB:{HGB}:{days}"})
        monkeypatch.setattr("features.agents.desk.is_name_of", lambda name, test: False)
        await check(bench, 31)
        item, = await items(bench)
        assert item["state"] == "open" and "name for the test fits: no" in item["reason"]
    asyncio.run(run())


@pytest.mark.parametrize("gone", [False, True])
def test_a_name_that_no_longer_fits(monkeypatch, gone):
    async def run():
        bench = Bench()
        case = await bench.finish("hemoglobin-code")
        if gone:  # As after a restart: the record and the lab's messages are lost, and the case keeps its copy
            for collection in (OBSERVATIONS, MESSAGES):
                while await bench.record.store.delete_one(collection, {}):
                    pass
        monkeypatch.setattr("features.agents.desk.is_name_of", lambda name, test: False)  # A rule of today
        assert await check(bench, 7) == found(checked=1, looks_wrong=1)
        item, = await items(bench)
        assert "The lab calls it: Hemoglobin" in item["reason"] and (recheck.NONE_LEFT in item["reason"]) == gone
    asyncio.run(run())


def test_a_unit_that_no_longer_fits(monkeypatch):
    async def run():
        bench = Bench()
        await bench.finish("hemoglobin-code")
        monkeypatch.setitem(catalog.BY_LOINC, HGB, catalog.BY_LOINC[HGB]._replace(unit="g/L"))
        assert await check(bench, 7) == found(checked=1, looks_wrong=1)
        assert "The unit fits: no" in (await items(bench))[0]["reason"]
    asyncio.run(run())


@pytest.mark.parametrize("keeps_the_message", [True, False])
def test_missing_results_are_neither_fine_nor_wrong(keeps_the_message):
    async def run():
        bench = Bench()
        case = await bench.finish("hemoglobin-code")
        for collection in (OBSERVATIONS, MESSAGES):
            while await bench.record.store.delete_one(collection, {}):
                pass
        if not keeps_the_message:
            await bench.store.update_one(CASES, {"id": case["id"]}, {"raw": None})
        assert await check(bench, 7) == found(checked=1, no_result=1)
        assert await items(bench) == []
        said = (await checks_in_trail(bench, case))[0]["outcomeDesc"]
        assert said.startswith(recheck.NONE_LEFT) and ("still fit" in said) == keeps_the_message
    asyncio.run(run())


def test_a_check_that_fails_is_made_again(monkeypatch):
    async def run():
        bench = Bench()
        case = await bench.finish("hemoglobin-code")
        await an_earlier_result(bench, case, 9.1)
        real = audit._add

        async def fails(*args):
            raise ConnectionError
        monkeypatch.setattr(audit, "_add", fails)
        assert await check(bench, 7) == found(failed=1)
        monkeypatch.setattr(audit, "_add", real)
        assert await check(bench, 8) == found(checked=1, looks_wrong=1)
        assert len(await items(bench)) == 1 and len(await checks_in_trail(bench, case)) == 1
    asyncio.run(run())


def test_the_item_closes_when_the_match_is_undone_or_the_case_is_gone():
    async def run():
        bench = Bench()
        one = await bench.finish("hemoglobin-code")
        await an_earlier_result(bench, one, 9.1)
        await check(bench, 7)
        await undo(bench.record, bench.store, one, "HGB", "You")
        item, = await items(bench)
        assert (item["state"], item["resolution"]) == ("closed", "The match was undone")
        await bench.store.update_one("agent_queue", {"id": item["id"]}, {"state": "open"})
        await bench.store.delete_one(CASES, {"id": one["id"]})
        assert "isn't kept" in (await items(bench))[0]["resolution"]
    asyncio.run(run())


# Two wrong matches, results that never came, and what a person does meanwhile

async def urine_approved(bench):
    case = await bench.start("urine-code")
    while case["state"] == "waiting":
        case = await bench.decide(case)
    return case


@pytest.mark.parametrize("seeded", [False, True])
def test_two_wrong_matches_do_not_vouch_for_each_other(seeded):
    async def run():
        bench = Bench()
        if seeded:
            for raw in generate_feed(datetime.now(timezone.utc)):
                await Ingest(bench.record).process(raw)
        for _ in range(2):
            await urine_approved(bench)
        assert await check(bench, 7) == found(checked=2, looks_wrong=2)
        reasons = [i["reason"] for i in await items(bench)]
        assert all(("big change from" if seeded else "far outside the usual range") in r for r in reasons)
        assert not any("from 14," in r for r in reasons)  # Never compared with the other wrong one
    asyncio.run(run())


def test_a_result_that_never_arrived_is_not_called_lost():
    async def run():
        bench = Bench()
        case = await bench.start("silent-replay")
        while case["state"] == "waiting":
            case = await bench.decide(case)
        assert await check(bench, 7) == found(checked=1, no_result=1)
        said = (await checks_in_trail(bench, case))[0]["outcomeDesc"]
        assert said.startswith(recheck.NONE_LEFT) and "no longer" not in said
    asyncio.run(run())


def test_a_new_nearest_value_does_not_reopen_an_item():
    async def run():
        bench = Bench()
        case = await bench.finish("hemoglobin-code")
        await an_earlier_result(bench, case, 9.1)
        await check(bench, 7)
        item, = await items(bench)
        await messages.close(bench.store, "me", item["id"], "Marked as done")
        for result in await bench.record.observations(case["mrn"], "laboratory"):
            if result["order"] == "F000000":  # The sentence would now name another value
                resource = {**result["resource"], "valueQuantity": {**result["resource"]["valueQuantity"], "value": 9.3}}
                await bench.record.store.update_one(OBSERVATIONS, {"id": result["id"]}, {"resource": resource})
        assert await check(bench, 30) == found(checked=1, looks_wrong=1)
        assert (await items(bench))[0]["state"] == "closed"
    asyncio.run(run())


def test_an_item_closed_while_it_is_being_written_stays_closed(monkeypatch):
    async def run():
        bench = Bench()
        case = await bench.finish("hemoglobin-code")
        await an_earlier_result(bench, case, 9.1)
        await check(bench, 7)
        real = bench.store.find_one

        async def closed_just_after_reading(collection, filters):
            read = await real(collection, filters)
            if collection == messages.QUEUE and read and read["state"] == "open":
                await messages.close(bench.store, "me", read["id"], "Marked as done")
            return read
        monkeypatch.setattr(bench.store, "find_one", closed_just_after_reading)
        await check(bench, 30)
        monkeypatch.setattr(bench.store, "find_one", real)
        item, = await items(bench)
        assert (item["state"], item["resolution"]) == ("closed", "Marked as done")
    asyncio.run(run())


def test_a_check_made_again_adds_no_second_event(monkeypatch):
    async def run():
        bench = Bench()
        case = await bench.finish("hemoglobin-code")
        real = bench.store.insert

        async def fails(collection, record):
            if record.get("state") == "done" and ":check:" in record.get("key", ""):
                raise ConnectionError
            return await real(collection, record)
        monkeypatch.setattr(bench.store, "insert", fails)
        assert await check(bench, 7) == found(failed=1)  # The event is written, the mark that it was isn't
        monkeypatch.setattr(bench.store, "insert", real)
        assert await check(bench, 8) == found(checked=1, no_problem_found=1)
        assert len(await checks_in_trail(bench, case)) == 1
    asyncio.run(run())


def test_the_time_budget_leaves_the_rest_for_the_next_run():
    async def run():
        bench = Bench()
        await bench.finish("hemoglobin-code")
        await bench.finish("platelet-code")
        assert await recheck.check_matches(bench.record, bench.store, later(7), budget=0) == found(left=2)
        assert await check(bench, 7) == found(checked=2, no_problem_found=2)
    asyncio.run(run())


def test_with_nothing_due_the_store_is_asked_twice(monkeypatch):
    async def run():
        bench = Bench()
        for _ in range(3):
            await bench.finish("hemoglobin-code")
        await check(bench, 30)
        calls = []
        for name in ("find", "insert", "update_one", "delete_one", "count"):
            async def counted(*args, _real=getattr(bench.store, name), **more):
                calls.append(args[0])
                return await _real(*args, **more)
            monkeypatch.setattr(bench.store, name, counted)
        assert await check(bench, 31) == found()
        assert calls == [CASES, "agent_actions"]
    asyncio.run(run())


def test_a_damaged_case_is_reported_as_new_once(monkeypatch):
    async def run():
        bench = Bench()
        good = await bench.finish("hemoglobin-code")
        bad = await bench.finish("platelet-code")
        steps = [{**s, "args": {}} if s.get("tool") == "add_code_match" else s for s in bad["steps"]]
        await bench.store.update_one(CASES, {"id": bad["id"]}, {"steps": steps})
        first = await check(bench, 7)
        assert first == found(checked=1, no_problem_found=1, failed=1) and script.broken(first)
        second = await check(bench, 8)
        assert second == found(failed_before=1) and not script.broken(second)
        assert len(await checks_in_trail(bench, good)) == 1
        await bench.store.update_one(CASES, {"id": bad["id"]}, {"steps": bad["steps"]})  # Mended
        assert await check(bench, 9) == found(checked=1, no_problem_found=1)
        assert not await bench.store.find_one("agent_actions", {"key": f"{bad['id']}:check:failed"})
    asyncio.run(run())


def test_several_that_fail_and_none_that_gets_through_is_a_failure():
    assert script.broken(found(failed_before=2))
    assert not script.broken(found(failed_before=2, checked=1))


# Who may start it, and what the queue shows

@pytest.fixture
def ours(github, monkeypatch):  # noqa: F811
    monkeypatch.setattr(agents.settings, "MATCH_CHECK_WORKFLOWS", OURS)


def proof(**changes):
    return {HEADER: token(**{"aud": script.Checks.audience, "workflow_ref": OURS, **changes})}


@pytest.mark.parametrize("headers", [
    lambda: {},
    lambda: {HEADER: "made-up"},
    lambda: proof(key=OTHER_KEY),
    lambda: proof(exp=1),
    lambda: proof(aud=OTHER_AUDIENCE),  # A token for experiments
    lambda: proof(workflow_ref=OURS.replace("joeflack4", "somebody")),
    lambda: proof(workflow_ref=OURS.replace("heads/main", "pull/7/merge")),
    lambda: proof(workflow_ref=OURS.replace("match-check", "experiments")),
])
def test_a_wrong_token_is_refused(ours, combined_client, headers):
    answer = combined_client.post("/api/agents/match-checks", headers=headers())
    assert answer.status_code == 403 and "Only the owner" in answer.json()["detail"]


def test_without_the_setting_nobody_may(github, combined_client):  # noqa: F811
    assert combined_client.post("/api/agents/match-checks", headers=proof()).status_code == 403


def test_through_the_api(ours, combined_client, monkeypatch):
    case = combined_client.post("/api/agents/cases", json={"scenario": "hemoglobin-code"}).json()
    address = f"/api/agents/cases/{case['id']}"
    combined_client.post(f"{address}/decision", json={"action_id": case["pending"]["id"], "approve": True})

    class Later(datetime):
        @classmethod
        def now(cls, zone=None):
            return later(7)
    monkeypatch.setattr(agents, "datetime", Later)
    monkeypatch.setattr("features.agents.desk.is_name_of", lambda name, test: False)
    answer = combined_client.post("/api/agents/match-checks", headers=proof())
    assert answer.json() == {**found(checked=1, looks_wrong=1), "survives_restart": False}
    assert "Matches checked: 1" in script.show(answer.json())
    monkeypatch.setattr(agents, "datetime", datetime)

    item, = [i for i in combined_client.get("/api/agents/queue").json()["items"] if i["kind"] == "check"]
    assert item["match"]["local_code"] == "HGB" and len(item["match"]["results"]) == 1 and item["match"]["approved_by"] == "You"
    close = f"/api/agents/queue/{item['id']}/close"
    assert combined_client.post(close, json={"how": "send_standard"}).status_code == 400
    combined_client.post(f"{address}/undo-match", json={"local_code": "HGB"})
    assert [i["resolution"] for i in combined_client.get("/api/agents/queue").json()["items"] if i["kind"] == "check"] == ["The match was undone"]

    sign_in(combined_client, "MRN1001", "/api")
    assert combined_client.post("/api/agents/match-checks", headers=proof()).status_code == 403  # Signing in still counts


def test_the_workflow_file_fits_the_app():
    from pathlib import Path

    text = (Path(__file__).parent.parent / ".github/workflows/match-check.yml").read_text()
    assert "scripts/check_matches.py" in text and "schedule:" in text and "workflow_dispatch:" in text
    assert "google-github-actions" not in text and "secrets." not in text
    assert "jq -r .cloudrun.enabled deploy/targets.json" in text and "2>&1 | tee" in text
    assert script.Checks.audience == agents.CHECK_AUDIENCE
