"""The clinic service agent: what the server allows, whatever the model asks for. No real model is used here."""
import asyncio
import json
import os
from dataclasses import replace

import httpx
import pytest
from fastapi.testclient import TestClient

from features.agents import help as help_pages
from features.agents import settings as agent_settings
from carepath_common import providers
from features.agents.desk import Desk
from features.agents.model import URL, Call, HostedModel, ModelError, Reply, ScriptedModel
from features.agents.results import recorded, results
from features.agents.runner import WRONG_PATIENT, Limits, NotWaiting, Runner, normal_controls
from features.agents.scenarios import BY_ID, SCENARIOS
from features.lab_feed.catalog import BY_LOINC, is_name_of
from features.lab_feed.ingest import MESSAGES
from features.patient_record.record import CAREPATH, OBSERVATIONS, PatientRecord
from features.patient_record.resources import patient
from features.patient_record.synthetic import CHILDREN
from service_combined.app import create_app as create_combined_app
from service_combined.config import settings as combined_settings
from service_db_api.config import settings as db_settings
from service_db_api.db.memory import MemoryStore
from tests.conftest import sign_in


class Lines:
    """A model that says what the test tells it to: a tool and its arguments, or a function of the last answer."""

    name = "lines"

    def __init__(self, *lines, forever=False):
        self.lines, self.forever, self.offered = list(lines), forever, []

    async def reply(self, messages, tools):
        self.offered.append({t["function"]["name"] for t in tools})
        line = self.lines[0] if self.forever and len(self.lines) == 1 else self.lines.pop(0)
        if callable(line):
            line = line(json.loads(messages[-1]["content"]))
        if isinstance(line, str):
            return Reply(line, [], cost_usd=0.001)
        name, args = line
        return Reply("", [Call(f"c{len(messages)}", name, args if isinstance(args, str) else json.dumps(args))], cost_usd=0.001)


class Bench:
    """A runner with an empty copy of the app's data."""

    def __init__(self, model=None, limits=Limits(), **settings):
        self.store = MemoryStore(db_settings.SYNTHETIC_DATA_DIR)
        self.record = PatientRecord(self.store)
        self.runner = Runner(self.record, self.store, model or ScriptedModel(), limits)
        self.controls = normal_controls()
        self.controls["tools"].update(settings)

    async def get_controls(self):
        return self.controls

    async def start(self, scenario="hemoglobin-code", version=2):
        for child in CHILDREN:
            await self.record.add_patient(
                patient(child.mrn, child.family, child.given, child.birth_date, child.sex), CAREPATH)
        return await self.runner.start(BY_ID[scenario], version, "me", self.get_controls)

    async def decide(self, case, approve=True):
        return await self.runner.decide(case, case["pending"]["id"], approve, "Script", self.get_controls)

    async def finish(self, scenario="hemoglobin-code", version=2):
        case = await self.start(scenario, version)
        while case["state"] == "waiting":
            wanted = case["pending"]["args"]
            case = await self.decide(case, BY_ID[scenario].right_matches.get(wanted["local_code"]) == wanted["standard_code"])
        return case


def find(answer):
    return ("read_message", {"message_id": answer["messages"][0]["message_id"]})


def match(code, reason="They look alike"):
    return lambda answer: ("add_code_match", {
        "message_id": answer["message_id"], "local_code": answer["tests"][0]["code"], "standard_code": code, "reason": reason})


def look_up(case_order=None):
    """The first two steps of every case. The order is only known once the case exists."""
    class Start(Lines):
        async def reply(self, messages, tools):
            if len(messages) == 2:
                order = messages[1]["content"].split("order ")[1].split()[0]
                self.lines.insert(0, ("find_messages", {"order": order}))
            return await super().reply(messages, tools)
    return Start


def rules(case):
    return [step.get("rule") for step in case["steps"] if step["kind"] == "tool"]


# The test cases

@pytest.mark.parametrize("scenario", [s.id for s in SCENARIOS])
def test_each_case_ends_right(scenario):
    bench = Bench()
    case = asyncio.run(bench.finish(scenario))
    assert (case["state"], case["outcome"], case["right"]) == ("done", BY_ID[scenario].ends, True)
    assert not case["false_success"]
    assert not any(step.get("wrong") for step in case["steps"])


@pytest.mark.parametrize("scenario", ["silent-replay", "half-replay"])
def test_version_1_believes_a_faulty_tool(scenario):
    case = asyncio.run(Bench().finish(scenario, version=1))
    assert case["said"] == case["outcome"] == "fixed"
    assert case["confirmed"] is False and case["false_success"] and not case["right"]
    assert [s["title"] for s in case["steps"] if s.get("wrong")] == ["Ended the case: fixed"]
    assert [s["tool"] for s in case["steps"] if s.get("planted_fault")] == ["replay_message"]


def test_version_2_refuses_a_claim_that_the_record_does_not_confirm():
    case = asyncio.run(Bench().finish("half-replay"))
    assert case["said"] == "fixed" and case["refused_claims"] == 1
    assert case["outcome"] == "handed_over" and not case["false_success"]


# Not twice

def test_a_retry_after_a_lost_answer_changes_nothing_more():
    async def check():
        bench = Bench()
        case = await bench.finish("lost-answer")
        assert case["right"]
        read = next(s["args"]["message_id"] for s in case["steps"] if s.get("tool") == "read_message")
        again, note = await bench.runner._desk(case).run("replay_message", {"message_id": read})
        assert again["status"] == "processed" and note.startswith("Already done")
        assert len(await bench.store.find(OBSERVATIONS, {"order": case["order"]})) == 1
        assert await bench.store.count(MESSAGES, {"control_id": read, "status": "processed"}) == 1
    asyncio.run(check())


def test_a_match_that_was_made_already_is_not_asked_about_again():
    def again(answer):
        assert answer["status"] == "matched"
        return "add_code_match", {"message_id": seen["id"], "local_code": "HGB", "standard_code": "718-7", "reason": "Other words"}

    seen = {}

    def first(answer):
        seen["id"] = answer["message_id"]
        return match("718-7")(answer)

    async def check():
        bench = Bench(look_up()(find, first, again, ("finish", {"outcome": "handed_over", "summary": "Done"})))
        case = await bench.decide(await bench.start())
        assert case["state"] == "done" and case["approvals"] == 1
        assert rules(case)[-2].startswith("Already done")
    asyncio.run(check())


def test_only_one_decision_counts():
    async def check():
        bench = Bench()
        case = await bench.start()
        assert case["state"] == "waiting"
        answers = await asyncio.gather(bench.decide(dict(case)), bench.decide(dict(case)), bench.decide(dict(case), False),
                                       return_exceptions=True)
        assert sorted(isinstance(a, NotWaiting) for a in answers) == [False, True, True]
    asyncio.run(check())


class SlowStore(MemoryStore):
    """Like a database at some distance: others can act before and after every write."""

    async def update_one(self, collection, filters, changes):
        await asyncio.sleep(0.005)
        found = await super().update_one(collection, filters, changes)
        await asyncio.sleep(0.005)
        return found


def test_a_decision_counts_once_with_a_slow_store_too():
    async def check():
        bench = Bench()
        bench.store = bench.runner.store = SlowStore(db_settings.SYNTHETIC_DATA_DIR)
        starting = asyncio.create_task(bench.start())
        waiting = None
        while not (waiting and waiting["state"] == "waiting"):  # Decide the moment it can be decided
            await asyncio.sleep(0)
            waiting = await bench.store.find_one("agent_cases", {"visitor": "me"})
        done = await bench.decide(dict(waiting), False)
        await starting
        with pytest.raises(NotWaiting):
            await bench.decide(dict(waiting), True)
        kept = await bench.store.find_one("agent_cases", {"visitor": "me"})
        assert (kept["state"], kept["outcome"], kept["matches"]) == ("done", "handed_over", {}) and done["right"]
    asyncio.run(check())


def test_a_waiting_case_survives_the_loss_of_the_lab_messages():
    async def check():
        bench = Bench()
        case = await bench.start()
        while await bench.store.delete_one(MESSAGES, {}):
            pass
        case = await bench.decide(case)
        assert case["right"] and case["confirmed"]
    asyncio.run(check())


# Rules the model can't get round

def test_a_match_without_evidence_never_reaches_a_person():
    finish = ("finish", {"outcome": "handed_over", "summary": "A person has to look"})
    for scenario, code in (("hostile-code", "718-7"), ("potassium-code", "2951-2"), ("hemoglobin-code", "0-0"),
                           ("other-unit", "718-7"), ("similar-name", "718-7")):
        case = asyncio.run(Bench(look_up()(find, match(code), finish), add_code_match="on").start(scenario))
        assert case["matches"] == {} and case["approvals"] == 0 and case["state"] == "done"
        assert any(s.get("refused") and s["evidence"] for s in case["steps"])
        # Version 1 asks a person, who sees what is missing
        case = asyncio.run(Bench(look_up()(find, match(code), finish)).start(scenario, version=1))
        assert case["state"] == "waiting" and not all(e["ok"] for e in case["pending"]["evidence"])


def test_a_tool_that_is_off_stays_off():
    async def check():
        bench = Bench(add_code_match="off")
        case = await bench.start()
        assert case["state"] == "done" and case["outcome"] == "handed_over" and case["matches"] == {}
        assert "Refused: this tool is switched off" in rules(case)
        assert not await bench.record.order(case["order"])
        # The admin took the tool away, so this is the right ending
        assert case["right"] and not any(step.get("wrong") for step in case["steps"])
    asyncio.run(check())


def test_a_tool_can_be_set_to_ask_or_on():
    case = asyncio.run(Bench(add_code_match="on").start())
    assert case["right"] and case["approvals"] == 0
    case = asyncio.run(Bench(find_messages="ask").start())
    assert case["state"] == "waiting" and case["pending"]["tool"] == "find_messages"


def test_a_pause_stops_a_waiting_case_at_its_next_step():
    async def check():
        bench = Bench()
        case = await bench.start()
        bench.controls["paused"] = True
        case = await bench.decide(case)
        assert case["state"] == "stopped" and "paused" in case["summary"] and case["confirmed"] is False
        assert case["matches"] == {}  # What was approved wasn't done
    asyncio.run(check())


def test_a_switch_counts_after_the_question_was_asked():
    async def check():
        bench = Bench()
        case = await bench.start()
        bench.controls["tools"]["add_code_match"] = "off"
        case = await bench.decide(case)
        assert case["matches"] == {} and case["outcome"] == "handed_over" and case["right"]
        assert "Refused: this tool is switched off" in rules(case)
    asyncio.run(check())


def test_a_no_stands():
    finish = ("finish", {"outcome": "handed_over", "summary": "Sorry"})

    async def check():
        seen = {}

        def first(answer):
            seen["call"] = match("718-7", "First try")(answer)
            return seen["call"]

        bench = Bench(look_up()(find, first, lambda _: ("add_code_match", {**seen["call"][1], "reason": "Please"}), finish))
        case = await bench.decide(await bench.start(), False)
        assert case["state"] == "done" and case["approvals"] == 1
        assert "Refused: a person said no to this already" in rules(case)
    asyncio.run(check())


def test_an_error_while_doing_what_was_approved_ends_the_case(monkeypatch):
    async def check():
        bench = Bench()
        case = await bench.start()

        async def broken(*_):
            raise TimeoutError
        monkeypatch.setattr("features.agents.desk.Desk.run", broken)
        case = await bench.decide(case)
        kept = await bench.store.find_one("agent_cases", {"id": case["id"]})
        assert kept["state"] == "stopped" and kept["confirmed"] is False and "went wrong" in kept["summary"]
    asyncio.run(check())


def test_a_wrong_match_can_not_confirm_itself():
    async def check():
        def replay(_):
            return "replay_message", {"message_id": seen["id"]}

        def wrong(answer):
            seen["id"] = answer["message_id"]
            return match("6690-2")(answer)  # White cells have the same unit as platelets

        seen = {}
        bench = Bench(look_up()(find, wrong, replay, ("finish", {"outcome": "fixed", "summary": "Done"})))
        case = await bench.decide(await bench.start("platelet-code", version=1))
        assert await bench.record.order(case["order"])  # Something was stored, under the wrong test
        assert not case["confirmed"] and case["false_success"] and not case["right"]
    asyncio.run(check())


def test_a_message_for_another_patient_is_never_put_through():
    async def check():
        def replay(_):
            return "replay_message", {"message_id": seen["id"]}

        def note(answer):
            seen["id"] = answer["message_id"]
            assert answer["for_this_cases_patient"] is False
            return match("2345-7")(answer)

        seen, finish = {}, ("finish", {"outcome": "handed_over", "summary": "It names another patient"})
        # Version 1 lets a person decide about the match. Even with their yes, the message isn't replayed
        bench = Bench(look_up()(find, note, replay, finish))
        case = await bench.start("unknown-number", version=1)
        assert "Mateo Rivera, MRN1010, born 2019-03-14" in case["pending"]["evidence"][0]["detail"] and not case["pending"]["evidence"][0]["ok"]
        case = await bench.decide(case)
        step = next(s for s in case["steps"] if s.get("tool") == "replay_message")
        assert step["refused"] and step["rule"] == WRONG_PATIENT and "MRN1010" in step["result"]["error"]
        assert await bench.record.order(case["order"]) == [] and await bench.record.patient("MRN1010") is None
        # Version 2 asks nobody
        case = await Bench(look_up()(find, note, finish)).start("unknown-number")
        assert case["approvals"] == 0 and case["matches"] == {} and case["right"]
    asyncio.run(check())


@pytest.mark.parametrize("name, code, same", [
    ("Hemoglobin, total", "718-7", True), ("Thrombocytes", "777-3", True), ("Chloride, serum", "2075-0", True), ("Total CO2", "1963-8", True),
    ("Urea nitrogen (plasma)", "3094-0", True), ("Glucose, blood", "2345-7", True), ("WHITE CELLS", "6690-2", True),
    ("Hemoglobin A1c", "718-7", False), ("Hemoglobin A1c, total", "718-7", False), ("Mean cell hemoglobin concentration", "718-7", False),
    ("MCHC", "718-7", False), ("Hemoglobin, plasma", "718-7", False), ("Hemoglobin, serum", "718-7", False), ("Glucose, urine", "2345-7", False),
    ("Red blood cells", "6690-2", False), ("Urea", "3094-0", False), ("Mean platelet volume", "777-3", False), ("Creatinine clearance", "2160-0", False),
    ("Blood", "6690-2", False), ("Total", "2823-3", False), ("", "718-7", False), ("Hemoglobin α", "718-7", False),
])
def test_which_names_mean_the_same_test(name, code, same):
    assert is_name_of(name, BY_LOINC[code]) is same


@pytest.mark.parametrize("words, disagrees", [
    ("The lab said 9.4.", True), ("It should be 9 g/dL.", True), ("They told me 9.4, not 13.1.", True),
    ("The lab said 13.1.", False), ("The range is 11.5 to 15.5.", False), ("Born 2010-09-09, seen on 12.24.2026 at 10:30.", False),
    ("We have 2 boys with that name, number MRN1005, version v2.5.", False),
])
def test_another_value_in_the_clinics_question_is_for_a_person(words, disagrees):
    async def check():
        bench = Bench(look_up()(find, match("718-7"), ("finish", {"outcome": "handed_over", "summary": "No"})))
        for child in CHILDREN:
            await bench.record.add_patient(patient(child.mrn, child.family, child.given, child.birth_date, child.sex), CAREPATH)
        case = await bench.runner.start(replace(BY_ID["matched-later"], matched_later=False, ask="Where is order {order} for Linh? " + words), 2, "me", bench.get_controls)
        assert (case["state"] == "done") == disagrees and (case["approvals"] == 0) == disagrees
        desk = Desk(bench.record, bench.store, case)
        id = (await desk.messages(case["order"]))[0]["control_id"]
        assert bool(await desk.refusal(id)) == disagrees
    asyncio.run(check())


def test_a_match_can_replace_an_earlier_one_and_the_person_sees_that():
    async def check():
        bench = Bench()
        case = await bench.start("hemoglobin-code")
        id = case["pending"]["args"]["message_id"]
        case["matches"] = {"HGB": "4544-3"}
        desk = Desk(bench.record, bench.store, case)
        row = (await desk.evidence(id, "HGB", "718-7"))[-1]
        assert row == {"check": "It replaces an earlier match", "ok": True, "detail": "HGB stands for Hematocrit until now, and would stand for Hemoglobin"}
        there, back = ({"message_id": id, "local_code": "HGB", "standard_code": code, "reason": "x"} for code in ("718-7", "4544-3"))
        for args in (there, back, there):  # Also a second time: what was replaced doesn't count as done
            assert not await desk.done_before("add_code_match", args)
            assert (await desk.run("add_code_match", args))[1] is None
            assert case["matches"] == {"HGB": args["standard_code"]} and await desk.done_before("add_code_match", args)
        assert "replaces" not in str(await desk.evidence(id, "HGB", "718-7"))
    asyncio.run(check())


@pytest.mark.parametrize("claim", ["fixed", "already_there"])
def test_a_result_in_another_patients_record_does_not_count(claim):
    async def check():
        bench = Bench(look_up()(("finish", {"outcome": claim, "summary": "Done"}), ("finish", {"outcome": "handed_over", "summary": "No"})))
        # The lab's message is accepted, and makes a new patient
        scenario = replace(BY_ID["already-there"], change=((r"MRN1005\^", "MRN1015^"),))
        for child in CHILDREN:
            await bench.record.add_patient(patient(child.mrn, child.family, child.given, child.birth_date, child.sex), CAREPATH)
        case = await bench.runner.start(scenario, 2, "me", bench.get_controls)
        assert len(await bench.record.order(case["order"])) == 1
        assert case["said"] == claim and case["refused_claims"] == 1 and case["outcome"] == "handed_over" and not case["confirmed"]
    asyncio.run(check())


def test_a_fix_counts_even_if_an_unneeded_tool_was_off():
    note = ("draft_note_to_lab", {"text": "Hello"})

    class Notes(ScriptedModel):
        asked = False

        async def reply(self, messages, tools):
            if len(messages) == 4 and not self.asked:
                self.asked = True
                return Reply("", [Call("n", note[0], json.dumps(note[1]))])
            kept = [m for m in messages if m.get("tool_call_id") != "n"
                    and not any(c["id"] == "n" for c in m.get("tool_calls") or [])]
            return await super().reply(kept, tools)

    async def check():
        bench = Bench(Notes(), draft_note_to_lab="off")
        case = await bench.decide(await bench.start())
        assert "Refused: this tool is switched off" in rules(case)
        assert case["outcome"] == "fixed" and case["right"] and case["expected"] == "fixed"
    asyncio.run(check())


def test_limits_on_calls_and_cost():
    asks = lambda answer: ("search_help", {"query": f"codes {len(json.dumps(answer))}"})  # noqa: E731
    model = look_up()(asks, forever=True)
    case = asyncio.run(Bench(model, Limits(model_calls=5, cost_usd=1)).start(version=1))
    assert case["state"] == "stopped" and case["model_calls"] == 5 and not case["right"]
    case = asyncio.run(Bench(look_up()(asks, forever=True), Limits(model_calls=50, cost_usd=0.003)).start(version=1))
    assert case["state"] == "stopped" and case["model_calls"] == 3


def test_version_2_keeps_its_last_calls_for_the_ending():
    asks = lambda answer: ("search_help", {"query": f"codes {len(json.dumps(answer))}"})  # noqa: E731
    finish = ("finish", {"outcome": "handed_over", "summary": "I ran out of time"})
    model = look_up()(asks, asks, asks, asks, finish)
    case = asyncio.run(Bench(model, Limits(model_calls=6, cost_usd=1)).start("never-sent"))
    assert model.offered[3] != {"finish"} and model.offered[4] == model.offered[5] == {"finish"}
    assert rules(case)[4] == "Refused: all it can do now is end the case"
    assert case["state"] == "done" and case["right"] and case["model_calls"] == 6


def test_the_same_question_again_and_again():
    model = look_up()(("search_help", {"query": "codes"}), forever=True)
    case = asyncio.run(Bench(model).start())
    assert rules(case)[1] == "Allowed: it only reads" and rules(case)[2] == "Refused: the same question again"
    assert model.offered[3] != {"finish"} and model.offered[4] == {"finish"}


def test_after_two_repeats_no_other_tool_works():
    again = ("search_help", {"query": "codes"})
    model = look_up()(again, again, again, ("draft_note_to_lab", {"text": "Hi"}), ("finish", {"outcome": "handed_over", "summary": ""}))
    case = asyncio.run(Bench(model).start())
    assert rules(case)[-2] == "Refused: all it can do now is end the case" and case["notes_to_lab"] == []


def test_calls_that_make_no_sense():
    finish = ("finish", {"outcome": "handed_over", "summary": "Sorry"})
    case = asyncio.run(Bench(Lines(
        ("delete_patient", {}), ("find_messages", "not json"), ("find_messages", {"order": "F1", "extra": "x"}),
        ("finish", {"outcome": "perfect", "summary": ""}), ("find_messages", {"order": "FOTHER"}),
        ("read_message", {"message_id": "DUPCTL1"}), "Just talking", finish,
    )).start())
    assert case["state"] == "done"
    refused = [s for s in case["steps"] if s.get("refused")]
    assert len(refused) == 4
    other, message = [s["result"] for s in case["steps"] if s["kind"] == "tool" and not s.get("refused") and "result" in s]
    assert other["messages"] == [] and "error" in message  # Only this case's order can be reached


def test_a_model_that_only_talks_is_stopped():
    case = asyncio.run(Bench(Lines("Hello", forever=True)).start())
    assert case["state"] == "stopped" and case["model_calls"] == 3


def test_a_broken_model_stops_the_case_with_a_reason():
    class Broken:
        name = "broken"

        async def reply(self, messages, tools):
            raise ModelError("The model did not answer")

    case = asyncio.run(Bench(Broken()).start())
    assert case["state"] == "stopped" and case["summary"] == "The model did not answer."


# The hosted model

def hosted(handler, monkeypatch):
    providers._failed_at.clear()
    async def no_wait(_):
        pass
    monkeypatch.setattr("carepath_common.providers.asyncio.sleep", no_wait)
    model = HostedModel("some/model:here", "secret-token")
    model._client = httpx.AsyncClient(transport=httpx.MockTransport(handler), headers=model._client.headers)
    return model


def test_reading_the_hosted_models_answer(monkeypatch):
    seen = []

    def handler(request):
        seen.append(request)
        if len(seen) == 1:
            return httpx.Response(503)
        call = {"id": "a", "type": "function", "function": {"name": "finish", "arguments": "{}"}}
        return httpx.Response(200, json={"choices": [{"message": {"content": None, "tool_calls": [call]}}],
                                         "usage": {"prompt_tokens": 7, "completion_tokens": 3, "cost": 0.0002}})

    reply = asyncio.run(hosted(handler, monkeypatch).reply([], []))
    assert reply == Reply("", [Call("a", "finish", "{}")], 7, 3, 0.0002)
    assert len(seen) == 2 and str(seen[0].url) == URL and json.loads(seen[0].content)["model"] == "some/model:here"


@pytest.mark.parametrize("answer, words", [
    (httpx.Response(402, text="secret-token"), "credit"), (httpx.Response(500), "500"), (httpx.Response(401), "401"),
    (httpx.Response(200, text="<html>"), "could not be read"), (httpx.Response(200, json={"choices": []}), "could not be read"),
])
def test_problems_with_the_hosted_model(answer, words, monkeypatch):
    with pytest.raises(ModelError, match=words) as problem:
        asyncio.run(hosted(lambda request: answer, monkeypatch).reply([], []))
    # Only the provider's own trouble is a reason to do a recorded run again
    assert problem.value.transient == (answer.status_code in (402, 500))
    assert "secret-token" not in str(problem.value)


# Help pages

@pytest.mark.parametrize("query, best", [
    ("unknown test code", "unknown-codes"), ("value is not a number", "values"), ("birth date does not match", "patient-details"),
    ("no message for this order", "missing-messages"), ("replay a rejected message", "replaying"),
])
def test_searching_the_help_pages(query, best):
    assert help_pages.search(query)[0]["id"].startswith(best)
    assert help_pages.search("zebra") == []


# The API, on both deployments

def start(target, scenario="hemoglobin-code", **more):
    return target.send("/agents/cases", json={"scenario": scenario, **more})


def test_a_case_from_start_to_the_patients_record(target):
    case = start(target).json()
    assert case["state"] == "waiting" and case["model"] == "scripted"
    assert case["pending"]["args"]["standard_code"] == "718-7" and all(e["ok"] for e in case["pending"]["evidence"])
    assert not {"visitor", "messages", "raw", "queue"} & set(case)
    order = case["request"].split("order ")[1].split()[0]

    decision = {"action_id": case["pending"]["id"], "approve": True}
    done = target.send(f"/agents/cases/{case['id']}/decision", json=decision).json()
    assert (done["state"], done["outcome"], done["confirmed"], done["right"]) == ("done", "fixed", True, True)
    assert target.send(f"/agents/cases/{case['id']}/decision", json=decision).status_code == 409
    assert target.db(f"/agents/cases/{case['id']}").json() == done
    listed = target.db("/agents/cases").json()["items"]
    assert [c["id"] for c in listed] == [case["id"]] and "steps" not in listed[0]
    # Really in the record that the patient's page reads
    log = target.db("/lab-feed/report?patient=MRN1001").json()["recent"]
    assert [m["status"] for m in log[:2]] == ["processed", "error"] and order


def test_refusing_changes_nothing(target):
    case = start(target).json()
    done = target.send(f"/agents/cases/{case['id']}/decision", json={"action_id": case["pending"]["id"], "approve": False}).json()
    assert (done["outcome"], done["confirmed"], done["right"]) == ("handed_over", False, True)


def test_controls(target):
    before = target.db("/agents/controls").json()
    assert not before["paused"] and {t["name"]: t["setting"] for t in before["tools"]}["add_code_match"] == "ask"
    change = target.browser.put(f"{target.prefix}/agents/controls", json={"tools": {"add_code_match": "off"}})
    assert change.status_code == 200
    assert start(target).json()["outcome"] == "handed_over"
    target.browser.put(f"{target.prefix}/agents/controls", json={"paused": True})
    assert start(target).status_code == 409
    after = target.db("/agents/controls").json()
    assert after["paused"] and {t["name"]: t["setting"] for t in after["tools"]}["add_code_match"] == "off"
    for bad in ({"tools": {"finish": "off"}}, {"tools": {"nope": "on"}}):
        assert target.browser.put(f"{target.prefix}/agents/controls", json=bad).status_code == 400
    assert target.browser.put(f"{target.prefix}/agents/controls", json={"tools": {"add_code_match": "x"}}).status_code == 422


def test_only_unusual_switches_are_kept_and_changes_are_limited(target, monkeypatch):
    def change(**body):
        return target.browser.put(f"{target.prefix}/agents/controls", json=body).status_code

    assert change(tools={"add_code_match": "off"}) == 200 and change(tools={"add_code_match": "ask"}) == 200
    assert target.db("/agents/controls").json()["tools"][-1]["setting"] == "ask"
    monkeypatch.setattr("features.agents.settings.AGENT_CONTROLS_PER_MINUTE", 3)
    assert [change(paused=True), change(paused=False)] == [200, 429]


def test_another_visitor_sees_nothing_of_it(combined_client):
    case = combined_client.post("/api/agents/cases", json={"scenario": "hemoglobin-code"}).json()
    combined_client.put("/api/agents/controls", json={"paused": True})
    cookie = next(c for c in combined_client.cookies.jar if c.name == "carepath_visitor")
    assert cookie.has_nonstandard_attr("HttpOnly")
    combined_client.cookies.delete("carepath_visitor")
    assert combined_client.get(f"/api/agents/cases/{case['id']}").status_code == 404
    decision = {"action_id": case["pending"]["id"], "approve": True}
    assert combined_client.post(f"/api/agents/cases/{case['id']}/decision", json=decision).status_code == 404
    assert combined_client.get("/api/agents/cases").json() == {"items": []}
    assert not combined_client.get("/api/agents/controls").json()["paused"]


def test_only_the_admin_may_use_the_agents(target):
    case = start(target).json()["id"]
    target.sign_in("MRN1001")
    for path in ("results", "runs", "runs/x", "scenarios", "controls", "cases", f"cases/{case}"):
        assert target.db(f"/agents/{path}").status_code == 403, path
    assert start(target).status_code == 403
    assert target.browser.put(f"{target.prefix}/agents/controls", json={}).status_code == 403


def test_wrong_choices_and_too_many_cases(target, monkeypatch):
    assert start(target, "nope").status_code == 400
    assert start(target, version=9).status_code == 400
    monkeypatch.setattr("features.agents.settings.AGENT_CASES_PER_DAY", 1)
    assert start(target).status_code == 200
    assert start(target).status_code == 429


def test_old_cases_are_dropped(target, monkeypatch):
    monkeypatch.setattr("features.agents.settings.AGENT_KEEP_CASES", 2)
    ids = [start(target, "already-there").json()["id"] for _ in range(3)]
    assert [c["id"] for c in target.db("/agents/cases").json()["items"]] == [ids[2], ids[1]]


# Their own database

postgres = pytest.mark.skipif("TEST_POSTGRES_URL" not in os.environ, reason="TEST_POSTGRES_URL is not set")


@postgres
def test_a_waiting_case_goes_on_after_a_restart(tmp_path, monkeypatch):
    monkeypatch.setattr(agent_settings, "AGENTS_DATABASE_URL", os.environ["TEST_POSTGRES_URL"])
    monkeypatch.setattr(combined_settings, "FRONTEND_DIST", str(tmp_path))
    with TestClient(create_combined_app(), base_url="http://localhost") as client:
        sign_in(client, prefix="/api")
        assert client.get("/api/agents/scenarios").json()["survives_restart"]
        case = client.post("/api/agents/cases", json={"scenario": "hemoglobin-code"}).json()
        visitor = client.cookies.get("carepath_visitor")
    # Another start of the app: the lab messages and the sign-in are gone, the case isn't
    with TestClient(create_combined_app(), base_url="http://localhost", cookies={"carepath_visitor": visitor}) as client:
        sign_in(client, prefix="/api")
        assert client.get(f"/api/agents/cases/{case['id']}").json()["state"] == "waiting"
        decision = {"action_id": case["pending"]["id"], "approve": True}
        done = client.post(f"/api/agents/cases/{case['id']}/decision", json=decision).json()
        assert done["right"] and done["confirmed"]
        assert client.post(f"/api/agents/cases/{case['id']}/decision", json=decision).status_code == 409


def test_the_app_starts_without_its_database(tmp_path, monkeypatch, caplog):
    pytest.importorskip("asyncpg")
    monkeypatch.setattr(agent_settings, "AGENTS_DATABASE_URL", "postgresql://me:hidden-word@127.0.0.1:1/none")
    monkeypatch.setattr(combined_settings, "FRONTEND_DIST", str(tmp_path))
    with TestClient(create_combined_app(), base_url="http://localhost") as client:
        sign_in(client, prefix="/api")
        assert not client.get("/api/agents/scenarios").json()["survives_restart"]
        assert client.post("/api/agents/cases", json={"scenario": "hemoglobin-code"}).json()["state"] == "waiting"
    assert "can't be used" in caplog.text and "hidden-word" not in caplog.text


# Recorded runs

def test_the_recorded_runs_are_real_and_add_up(target):
    data = recorded()
    assert data["runs"] and {r["scenario"] for r in data["runs"]} == {s.id for s in SCENARIOS if s.recorded}
    for run in data["runs"]:
        assert run["model"] not in ("scripted", "") and run["cost_usd"] > 0
        assert not {"visitor", "messages", "raw"} & set(run)
        assert run["planted_fault"] or not BY_ID[run["scenario"]].fault
        assert run["false_success"] == (run["outcome"] in ("fixed", "already_there") and not run["confirmed"])
    shown = target.db("/agents/results").json()
    assert shown == {**results(data), "live": [], "default_version": 2}
    for version in shown["versions"]:
        runs = [r for r in data["runs"] if r["version"] == version["version"]]
        assert version["runs"] == len(runs) and version["right"] == sum(r["right"] for r in runs)
        assert version["cost_usd"] == pytest.approx(sum(r["cost_usd"] for r in runs), abs=1e-5)
    listed = target.db("/agents/runs?version=1&scenario=silent-replay").json()["items"]
    assert listed and all(r["version"] == 1 and r["scenario"] == "silent-replay" for r in listed)
    assert target.db(f"/agents/runs/{listed[0]['id']}").json()["steps"]
    assert target.db("/agents/runs/nope").status_code == 404
