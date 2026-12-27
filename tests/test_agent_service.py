"""Version 2 cases on MultiPaaS: what CarePath asks of it, and what it lets it do. The service itself is a stand-in here."""
import asyncio
import json
import re
import time
from contextlib import nullcontext
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import features.agents as agents
from carepath_common.settings import file_values
from features.agents import settings as agent_settings
from features.agents.desk import NO_SUCH_MESSAGE, OTHER_PATIENT, OTHER_VALUE
from features.agents.model import ScriptedModel
from features.agents.runner import CASES, MULTIPAAS, PAUSED, Runner, normal_controls
from features.agents.scenarios import BY_ID, SCENARIOS
from features.agents.service_client import ServiceClient, access
from features.agents.service_file import AGENT_VERSION, version_of
from features.agents.service_runner import RESTARTED, ServiceRunner, stricter
from features.agents.service_steps import ASKS_NOW, OFF, PAUSED_NOW
from features.agents.service_tools import MAX_BODY, AgentTools, router
from features.patient_record.record import OBSERVATIONS
from scripts import make_agents_file
from service_combined.app import create_app as create_combined_app
from service_combined.config import settings as combined_settings
from tests.conftest import sign_in
from tests.fake_agent_service import APP_KEY, FILE, PASS_KEY, FakeService, make_pass
from tests.test_agents import Bench, find, look_up, match, rules
from tests.test_deploy_config import TARGETS
from tests.test_gate import PASSWORD

URL = "http://localhost:1"
DONE = ("finish", {"outcome": "handed_over", "summary": "A person has to look"})


@pytest.fixture(autouse=True)
def quick(monkeypatch):
    monkeypatch.setattr(ServiceRunner, "look_every", 0.01)
    monkeypatch.setattr("features.agents.service_client.WAITS", (0, 0))
    monkeypatch.setattr(ServiceClient._ask, "__defaults__", (0, (0, 0), 200))


class ServiceBench(Bench):
    """A bench whose version 2 cases run on the service."""

    def __init__(self, model=None, **settings):
        super().__init__(**settings)
        self.service = FakeService(model or ScriptedModel())
        self.runner = ServiceRunner(self.record, self.store, ScriptedModel(), service=ServiceClient(URL, APP_KEY, self.service.transport))
        self.service.app = self.app = FastAPI()
        self.app.include_router(router)

        async def controls(visitor):
            assert visitor == "me"
            return self.controls
        self.app.state.agent_tools = AgentTools(PASS_KEY, self.record, self.store, controls)

    async def call(self, tool, arguments, sub, **changes):
        """As the service would call a tool, or as somebody who tries to."""
        body = changes.pop("body", None) or json.dumps({"arguments": arguments}).encode()
        header = changes.pop("header", None) or f"Bearer {make_pass(**{'tool': tool, 'body': body, 'sub': sub, **changes})}"
        async with httpx.AsyncClient(transport=httpx.ASGITransport(self.app), base_url="http://carepath") as http:
            return await http.post(f"/agent-tools/{tool}", content=body, headers={"Authorization": header})

    async def kept(self, case):
        return await self.store.find_one(CASES, {"id": case["id"]})

    async def running(self, scenario="hemoglobin-code", **more):
        """A case that the service works on, for calls made by hand."""
        case = await self.start(scenario)
        run = {"state": "running", "pending": None, "waiting_for": None, "run_id": "r" * 32, **more}
        return await self.store.update_one(CASES, {"id": case["id"]}, run)


# The agents file

def test_the_agents_file_is_up_to_date():
    assert make_agents_file.FILE.read_text(encoding="utf-8") == make_agents_file.text(), "run python scripts/make_agents_file.py"
    agent = make_agents_file.content()["agents"]["clinic_service"]
    assert {tool["name"]: tool["mode"] for tool in agent["tools"]} == normal_controls()["tools"]
    assert [tool["name"] for tool in agent["tools"] if tool.get("evidence")] == ["add_code_match"] and agent["check"]
    assert "scope" not in agent


def test_any_change_to_the_agent_changes_its_version(monkeypatch):
    agent = make_agents_file.content()["agents"]["clinic_service"]
    assert agent["version"] == AGENT_VERSION == version_of(agent) and re.fullmatch(r"2-[0-9a-f]{12}", AGENT_VERSION)
    assert version_of({**agent, "version": "other"}) == AGENT_VERSION
    tools = [{**agent["tools"][0], "mode": "ask"}, *agent["tools"][1:]]
    others = {version_of({**agent, **change}) for change in ({"instructions": "Be nice"}, {"tools": tools}, {"check": False})}
    assert len(others | {AGENT_VERSION}) == 4


def test_another_version_in_the_service_is_an_error_in_the_log(caplog):
    async def check():
        bench = ServiceBench()
        case = await bench.start()
        assert case["agent_version"] == AGENT_VERSION and "version" not in caplog.text
        bench.service.version = "2-older"
        assert (await bench.decide(case))["right"] and "version" not in caplog.text  # It began with the right one
        case = await bench.start()
        assert case["agent_version"] == "2-older" and case["state"] == "waiting"  # It goes on
        error, = [r for r in caplog.records if r.levelname == "ERROR"]
        assert "2-older" in error.getMessage() and AGENT_VERSION in error.getMessage()
    asyncio.run(check())


# The same as the built-in loop

def shape(case):
    """What the pages show of the steps, without what differs between any two cases."""
    ids = "|".join([case["order"], *(s["args"]["message_id"] for s in case["steps"] if "message_id" in (s.get("args") or {}))])
    def text(step):  # After this, the scripted model repeats the refusal, and each loop has its own words for that
        return (step.get("text") or "").partition("I couldn't finish this")[0] or bool(step.get("text"))
    return [(step["kind"], re.sub(ids, "ID", step["title"]), text(step), *(step.get(key) for key in ("tool", "rule", "refused", "approved", "by",
             "planted_fault", "wrong"))) for step in case["steps"]]


@pytest.mark.parametrize("scenario", [s.id for s in SCENARIOS])
def test_each_case_ends_as_with_the_built_in_loop(scenario):
    async def check():
        bench = ServiceBench()
        case, other = await bench.finish(scenario), await Bench().finish(scenario)
        assert (case["state"], case["outcome"], case["right"], case["loop"]) == ("done", BY_ID[scenario].ends, True, MULTIPAAS)
        for field in ("said", "approvals", "approvals_refused", "refused_claims", "model_calls", "model", "false_success", "blocked", "matches"):
            assert case[field] == other[field], field
        assert shape(case) == shape(other)
        assert {k: v for k, v in (await bench.kept(case)).items() if k != "_id"} == case
    asyncio.run(check())


def test_a_false_fixed_is_refused():
    case = asyncio.run(ServiceBench().finish("half-replay"))
    assert case["said"] == "fixed" and case["refused_claims"] == 1 and case["outcome"] == "handed_over" and not case["false_success"]
    refused = next(s for s in case["steps"] if s.get("tool") == "finish" and s.get("refused"))
    assert refused["rule"] == "Refused: the patient's record doesn't agree" and "Hematocrit" in refused["result"]["error"]


def test_version_1_stays_on_the_built_in_loop():
    bench = ServiceBench()
    case = asyncio.run(bench.finish("silent-replay", version=1))
    assert case["false_success"] and case["loop"] == "built-in" and bench.service.asked == []


# The pass

@pytest.mark.parametrize("wrong", [
    {"key": "another-key-0123456789-0123456789-012345"}, {"algorithm": "HS512"}, {"key": "", "algorithm": "none"},
    {"exp": int(time.time()) - 60}, {"iss": "someone"}, {"aud": "shop"}, {"org": "other"}, {"tool": "read_message"}, {"body_sha256": "0" * 64},
    *({"without": [claim]} for claim in ("exp", "iss", "aud", "org", "sub", "run", "tool", "key", "body_sha256")),
    {"header": "Bearer nonsense"}, {"header": "Basic abc"}, {"header": "Bearer "},
], ids=str)
def test_a_wrong_pass_opens_nothing(wrong):
    async def check():
        bench = ServiceBench()
        case = await bench.running()
        ask = {"order": case["order"]}
        good = await bench.call("find_messages", ask, case["id"])
        assert good.status_code == 200 and good.json()["messages"]
        if "tool" in wrong:  # Right for another tool
            body = json.dumps({"arguments": ask}).encode()
            answer = await bench.call("find_messages", ask, case["id"], header=f"Bearer {make_pass('read_message', body, case['id'])}")
        else:
            answer = await bench.call("find_messages", ask, case["id"], **wrong)
        assert (answer.status_code, answer.json()) == (401, {"error": "Wrong pass"})
    asyncio.run(check())


def test_only_the_case_in_the_pass_can_be_reached():
    async def check():
        bench = ServiceBench()
        case, other = await bench.running(), await bench.running("potassium-code")
        assert (await bench.call("find_messages", {"order": other["order"]}, case["id"])).json()["messages"] == []
        theirs = (await bench.call("find_messages", {"order": other["order"]}, other["id"])).json()["messages"][0]["message_id"]
        assert (await bench.call("read_message", {"message_id": theirs}, case["id"])).json() == {"error": NO_SUCH_MESSAGE}
        assert (await bench.call("replay_message", {"message_id": theirs}, case["id"])).status_code == 409
        extra = await bench.call("find_messages", {"order": other["order"], "case": other["id"]}, case["id"])
        assert extra.status_code == 400
        for sub, run in (("nobody", "r" * 32), (case["id"], "s" * 32)):
            assert (await bench.call("find_messages", {"order": case["order"]}, sub, run=run)).json() == {"error": "This case isn't running"}
    asyncio.run(check())


def test_another_value_in_the_clinics_question_is_refused_here_too():
    async def check():
        bench = ServiceBench()
        case = await bench.running("other-value")
        id = (await bench.call("find_messages", {"order": case["order"]}, case["id"])).json()["messages"][0]["message_id"]
        answer = await bench.call("replay_message", {"message_id": id}, case["id"])
        assert answer.status_code == 409 and answer.json()["error"].startswith(OTHER_VALUE) and "9.4" in answer.json()["error"]
        assert (await bench.call("check", {}, case["id"])).json()["confirmed"] is False
    asyncio.run(check())


def test_a_message_for_another_patient_is_refused_here_too():
    """Whatever the service asks for, and also if a person approved it."""
    async def check():
        bench = ServiceBench()
        case = await bench.running("unknown-number")
        id = (await bench.call("find_messages", {"order": case["order"]}, case["id"])).json()["messages"][0]["message_id"]
        wanted = {"message_id": id, "local_code": "GLU", "standard_code": "2345-7", "reason": "Same name"}
        found = (await bench.call("evidence", {"tool": "add_code_match", "arguments": wanted}, case["id"])).json()["evidence"]
        assert [e["ok"] for e in found] == [False, True, True, True, True] and "MRN1010" in found[0]["detail"]
        answer = await bench.call("replay_message", {"message_id": id}, case["id"])
        assert answer.status_code == 409 and answer.json()["error"].startswith(OTHER_PATIENT)
        assert (await bench.call("check", {}, case["id"])).json()["confirmed"] is False
        assert await bench.record.order(case["order"]) == []
    asyncio.run(check())


@pytest.mark.parametrize("state", ["waiting", "done", "stopped"])
def test_a_case_that_is_not_running_has_no_tools(state):
    async def check():
        bench = ServiceBench()
        case = await bench.running(state=state)
        for tool in ("find_messages", "check", "evidence"):
            assert (await bench.call(tool, {"order": case["order"]}, case["id"])).status_code == 409
        built_in = await bench.running(loop="built-in")
        assert (await bench.call("find_messages", {"order": built_in["order"]}, built_in["id"])).status_code == 409
    asyncio.run(check())


def test_calls_that_make_no_sense():
    async def check():
        bench = ServiceBench()
        id = (await bench.running())["id"]
        assert (await bench.call("find_messages", {}, id, body=b"x" * (MAX_BODY + 1))).status_code == 413
        for body in (b"not json", b"[]", b'{"arguments": []}', b"{}"):
            assert (await bench.call("find_messages", {}, id, body=body)).status_code == 400
        for tool in ("finish", "delete_patient", "messages", "find_messages"):
            assert (await bench.call(tool, {"nope": 1}, id)).status_code == 400, tool
        assert (await bench.call("evidence", {"tool": "replay_message", "arguments": {}}, id)).status_code == 400
    asyncio.run(check())


def test_a_repeated_change_happens_once():
    async def check():
        bench = ServiceBench()
        case = await bench.running("matched-later")
        message = (await bench.call("find_messages", {"order": case["order"]}, case["id"])).json()["messages"][0]["message_id"]
        answers = [await bench.call("replay_message", {"message_id": message}, case["id"]) for _ in range(3)]
        assert [a.json() for a in answers] == [{"status": "processed", "reason": None}] * 3
        assert len(await bench.store.find(OBSERVATIONS, {"order": case["order"]})) == 1
        for _ in range(2):
            assert (await bench.call("draft_note_to_lab", {"text": "Hello"}, case["id"])).status_code == 200
        assert (await bench.kept(case))["notes_to_lab"] == ["Hello"]
    asyncio.run(check())


def test_a_rejected_replay_may_be_tried_again():
    async def check():
        bench = ServiceBench()
        case = await bench.running()
        message = (await bench.call("find_messages", {"order": case["order"]}, case["id"])).json()["messages"][0]["message_id"]
        rejected = await bench.call("replay_message", {"message_id": message}, case["id"])
        assert rejected.status_code == 409 and "unknown test code" in rejected.json()["error"].lower()
        await bench.store.update_one(CASES, {"id": case["id"]}, {"matches": {"HGB": "718-7"}})
        assert (await bench.call("replay_message", {"message_id": message}, case["id"])).json()["status"] == "processed"
    asyncio.run(check())


def test_a_match_needs_an_approval_that_carepath_knows_of():
    async def check():
        bench = ServiceBench()
        case = await bench.running()
        message = (await bench.call("find_messages", {"order": case["order"]}, case["id"])).json()["messages"][0]["message_id"]
        wanted = {"message_id": message, "local_code": "HGB", "standard_code": "718-7", "reason": "They look alike"}
        answer = await bench.call("add_code_match", wanted, case["id"])
        assert (answer.status_code, answer.json()) == (409, {"error": ASKS_NOW})
        assert (await bench.kept(case))["matches"] == {}
    asyncio.run(check())


# The visitor's switches

def test_only_stricter_switches_are_sent():
    tools = normal_controls()["tools"]
    assert stricter(tools) == {} and stricter({**tools, "add_code_match": "on"}) == {}
    assert stricter({**tools, "add_code_match": "off", "read_message": "ask"}) == {"add_code_match": "off", "read_message": "ask"}


def test_a_tool_can_be_set_to_on():
    bench = ServiceBench(add_code_match="on")
    case = asyncio.run(bench.start())
    assert case["right"] and case["approvals"] == 0 and case["matches"] == {"HGB": "718-7"}
    assert not [s for s in case["steps"] if s["kind"] == "approval"]
    assert next(s for s in case["steps"] if s.get("tool") == "add_code_match")["rule"] == "Allowed: this tool is on"


def test_a_tool_can_be_set_to_ask():
    async def check():
        bench = ServiceBench(find_messages="ask")
        case = await bench.start()
        assert case["state"] == "waiting" and case["pending"]["tool"] == "find_messages" and case["pending"]["evidence"] == []
        case = await bench.decide(case)
        assert case["pending"]["tool"] == "add_code_match" and case["approvals"] == 2
        assert [s["rule"] for s in case["steps"] if s.get("tool") == "find_messages"][-1] == "Allowed: approved by a script"
        case = await bench.decide(case)
        assert case["right"]
    asyncio.run(check())


@pytest.mark.parametrize("when", ["before", "while it waits", "in the middle"])
def test_a_tool_that_is_switched_off(when):
    async def check():
        bench = ServiceBench()
        if when == "before":
            bench.controls["tools"]["add_code_match"] = "off"
        if when == "in the middle":
            async def switch(name):
                if name == "search_help":
                    bench.controls["tools"]["add_code_match"] = "off"
            bench.service.before_tool = switch
        case = await bench.start()
        if when == "while it waits":
            bench.controls["tools"]["add_code_match"] = "off"
            case = await bench.decide(case)
        assert case["matches"] == {} and case["outcome"] == "handed_over" and case["right"]
        assert "Refused: this tool is switched off" in rules(case)
        assert case["approvals"] == (when == "while it waits")
    asyncio.run(check())


@pytest.mark.parametrize("setting, words", [("off", OFF), ("ask", ASKS_NOW)])
def test_a_tool_that_was_on_is_refused_from_the_moment_it_is_switched(setting, words):
    async def check():
        bench = ServiceBench()

        async def switch(name):
            if name == "replay_message":
                bench.controls["tools"]["replay_message"] = setting
        case = await bench.start()
        bench.service.before_tool = switch
        case = await bench.decide(case)
        step = next(s for s in case["steps"] if s.get("tool") == "replay_message")
        assert step["refused"] and step["result"] == {"error": words} and not step["planted_fault"]
        assert case["outcome"] == "handed_over" and case["right"] and not await bench.record.order(case["order"])
    asyncio.run(check())


@pytest.mark.parametrize("before", ["read_message", "evidence", "check"])
def test_a_pause_in_the_middle_ends_the_case_and_the_run(before):
    async def check():
        bench = ServiceBench()

        async def pause(name):
            if name == before:
                bench.controls["paused"] = True
        bench.service.before_tool = pause
        case = await bench.finish()
        assert (case["state"], case["summary"], case["confirmed"]) == ("stopped", PAUSED, before == "check")
        assert any(s.get("refused") and PAUSED_NOW in s["result"]["error"] for s in case["steps"])
        assert [run["status"] for run in bench.service.runs.values()] != ["running"]
        assert (await bench.kept(case))["state"] == "stopped"
    asyncio.run(check())


def test_a_pause_stops_a_waiting_case_at_its_next_step():
    async def check():
        bench = ServiceBench()
        case = await bench.start()
        bench.controls["paused"] = True
        case = await bench.decide(case)
        assert case["state"] == "stopped" and case["summary"] == PAUSED and case["matches"] == {}
        assert case["steps"][-2]["kind"] == "approval"  # What was decided can still be seen
        assert [run["status"] for run in bench.service.runs.values()] == ["stopped"]
    asyncio.run(check())


# A person's answer

def test_a_refused_approval_changes_nothing():
    async def check():
        bench = ServiceBench()
        case = await bench.decide(await bench.start(), False)
        assert (case["outcome"], case["right"], case["matches"], case["approvals_refused"]) == ("handed_over", True, {}, 1)
        step = next(s for s in case["steps"] if s["kind"] == "approval")
        assert step["title"] == "Refused" and step["by"] == "Script" and all(e["ok"] for e in step["evidence"])
    asyncio.run(check())


@pytest.mark.parametrize("first_answer", [True, False])
def test_the_same_match_in_other_words_is_not_asked_about_again(first_answer):
    async def check():
        seen = {}

        def first(answer):
            seen["call"] = match("718-7", "First try")(answer)
            return seen["call"]

        bench = ServiceBench(look_up()(find, first, lambda _: ("add_code_match", {**seen["call"][1], "reason": "Please"}), DONE))
        case = await bench.decide(await bench.start(), first_answer)
        assert case["state"] == "done" and case["approvals"] == 1
        expected = "Already done, so it wasn't repeated" if first_answer else "Refused: a person said no to this already"
        assert rules(case)[-2].startswith(expected)
    asyncio.run(check())


def test_jevs_opinion_stays_with_the_approval():
    async def check():
        bench = ServiceBench()
        case = await bench.start()
        opinion = {"needs_person": False, "sure": 0.1}
        await bench.store.update_one(CASES, {"id": case["id"]}, {"pending": {**case["pending"], "second_opinion": opinion}})
        case = await bench.decide(case)
        assert next(s for s in case["steps"] if s["kind"] == "approval")["second_opinion"] == opinion
    asyncio.run(check())


# When the service has trouble

def test_the_service_is_down():
    async def check():
        bench = ServiceBench()
        bench.service.troubles = [httpx.ConnectError("no")] * 9
        case = await bench.start()
        assert (case["state"], case["summary"], case["right"]) == ("stopped", "The agent service did not answer.", False)
        assert (await bench.kept(case))["state"] == "stopped" and case["model_failed"]

        bench = ServiceBench()
        case = await bench.start()
        bench.service.troubles = [503] * 9
        case = await bench.decide(case)
        assert case["state"] == "stopped" and "did not answer" in case["summary"] and case["matches"] == {}
    asyncio.run(check())


@pytest.mark.parametrize("status, words", [(429, "busy"), (401, "didn't accept"), (422, "didn't accept")])
def test_the_service_says_no(status, words):
    async def check():
        bench = ServiceBench()
        bench.service.troubles = [status] * 9
        case = await bench.start()
        assert case["state"] == "stopped" and words in case["summary"] and case["model_failed"] == (status == 429)
    asyncio.run(check())


def test_after_a_busy_minute_the_visitor_can_try_again():
    """All visitors share the service's runs per minute. Whoever comes too late is told so, and nothing is left over."""
    async def check():
        bench = ServiceBench()
        bench.service.troubles = [429] * 9
        case = await bench.start()
        assert case["summary"] == "The agent service is busy. Please try again in a minute." and not bench.service.runs
        bench.service.troubles = []
        assert (await bench.finish())["right"]
    asyncio.run(check())


@pytest.mark.parametrize("target", ["uat", "cloudrun"])
def test_one_visitor_alone_cannot_use_up_the_service(target):
    runs = int(TARGETS[target]["agents"]["env"]["AGENTS_RUNS_PER_MINUTE"])
    own = TARGETS[target]["env"].get("AGENT_CASES_PER_MINUTE") or file_values()["AGENT_CASES_PER_MINUTE"]
    assert 0 < int(own) <= runs / 2


def test_a_lost_answer_starts_and_decides_nothing_twice():
    async def check():
        bench = ServiceBench()
        bench.service.troubles = [httpx.ReadError("cut off")]
        case = await bench.start()
        assert case["state"] == "waiting" and len(bench.service.runs) == 1
        bench.service.troubles = [httpx.ReadError("cut off")]
        case = await bench.decide(case)
        assert case["right"] and [s["kind"] for s in case["steps"]].count("approval") == 1
    asyncio.run(check())


def test_a_case_does_not_go_on_for_ever(monkeypatch):
    class Slow(ScriptedModel):
        async def reply(self, messages, tools):
            await asyncio.sleep(0 if len(messages) < 6 else 0.6)
            return await super().reply(messages, tools)

    monkeypatch.setattr(ServiceRunner, "most", 0.3)
    case = asyncio.run(ServiceBench(Slow()).start())
    assert case["state"] == "stopped" and "too long" in case["summary"] and len(case["steps"]) > 3


# Cases left behind by an app that died

def silent(seconds):
    return {"updated_at": (datetime.now(timezone.utc) - timedelta(seconds=seconds)).isoformat(timespec="milliseconds")}


async def left_behind(bench, **more):
    """A case whose app died while the service was working on it."""
    held = asyncio.Event()

    async def hold(_):
        await held.wait()
    bench.service.before_tool = hold
    working = asyncio.create_task(bench.start())
    while not (case := await bench.store.find_one(CASES, {"visitor": "me"})) or not case["run_id"]:
        await asyncio.sleep(0.01)
    working.cancel()
    await asyncio.gather(working, return_exceptions=True)
    held.set()
    return await bench.store.update_one(CASES, {"id": case["id"]}, more)


def test_a_new_start_ends_what_died_with_the_app():
    async def check():
        bench = ServiceBench()
        case = await left_behind(bench, **silent(60))
        assert case["state"] == "running"
        await bench.runner.stop_left_behind()
        kept = await bench.kept(case)
        assert (kept["state"], kept["summary"]) == ("stopped", RESTARTED)
        run = bench.service.runs[case["run_id"]]
        await bench.service.tasks[run["id"]]
        assert run["status"] == "stopped" and [a[1] for a in bench.service.asked].count("stop") == 1
        await bench.runner.stop_left_behind()  # Nothing is left to do
        assert [a[1] for a in bench.service.asked].count("stop") == 1
    asyncio.run(check())


def test_a_case_that_another_copy_of_the_app_works_on_is_left_alone(monkeypatch):
    monkeypatch.setattr(ServiceRunner, "beat_every", 0.02)
    monkeypatch.setattr("features.agents.service_runner.SILENT", timedelta(seconds=0.3))

    async def check():
        bench = ServiceBench()

        async def slow(name):  # Longer than SILENT, and nothing else is saved meanwhile
            await asyncio.sleep(0.5 if name == "find_messages" else 0)
        bench.service.before_tool = slow
        working = asyncio.create_task(bench.start())
        while not (await bench.store.find(CASES, {"state": "running"})):
            await asyncio.sleep(0.01)
        other = ServiceRunner(bench.record, bench.store, ScriptedModel(), service=ServiceClient(URL, APP_KEY, bench.service.transport))
        await asyncio.wait_for(other.stop_left_behind(), 5)  # It watches until the case waits for a person
        assert (await working)["state"] == "waiting" and not [a for a in bench.service.asked if a[1] == "stop"]
    asyncio.run(check())


def test_a_copy_that_dies_during_a_deploy_is_noticed_later(monkeypatch):
    monkeypatch.setattr(ServiceRunner, "beat_every", 0.02)
    monkeypatch.setattr("features.agents.service_runner.SILENT", timedelta(seconds=0.2))

    async def check():
        bench = ServiceBench()
        case = await left_behind(bench, **silent(0))
        assert await bench.runner._may_be_alive(case["id"])
        await asyncio.wait_for(bench.runner.stop_left_behind(), 5)
        assert (await bench.kept(case))["state"] == "stopped"
    asyncio.run(check())


def test_a_sign_of_life_at_the_last_moment_counts(monkeypatch):
    async def check():
        bench = ServiceBench()
        case = await left_behind(bench, **silent(60))
        find_one = bench.store.find_one

        async def then_a_beat(*args):
            found = await find_one(*args)
            await bench.store.update_one(CASES, {"id": case["id"]}, silent(0))
            return found
        with monkeypatch.context() as patched:
            patched.setattr(bench.store, "find_one", then_a_beat)
            assert await bench.runner._may_be_alive(case["id"])
        assert (await bench.kept(case))["state"] == "running" and not [a for a in bench.service.asked if a[1] == "stop"]
    asyncio.run(check())


@pytest.mark.parametrize("more", [{"state": "waiting"}, {"state": "done"}, {"loop": "built-in"}], ids=str)
def test_other_cases_are_not_touched(more):
    async def check():
        bench = ServiceBench()
        case = await left_behind(bench, **silent(600), **more)
        await bench.runner.stop_left_behind()
        assert await bench.kept(case) == case and not [a for a in bench.service.asked if a[1] == "stop"]
    asyncio.run(check())


def test_a_case_ends_also_if_its_run_cannot_be_stopped(caplog):
    async def check():
        bench = ServiceBench()
        case = await left_behind(bench, **silent(60))
        bench.service.troubles = [httpx.ConnectError("no")] * 9
        await bench.runner.stop_left_behind()
        assert (await bench.kept(case))["state"] == "stopped" and "could not be stopped" in caplog.text
        assert (await bench.call("check", {}, case["id"], run=case["run_id"])).json() == {"error": "This case isn't running"}
    asyncio.run(check())


def test_steps_are_saved_as_they_come():
    async def check():
        bench, seen = ServiceBench(), []

        async def look(name):
            await asyncio.sleep(0.05)
            seen.append(len((await bench.store.find_one(CASES, {"visitor": "me"}))["steps"]))
        bench.service.before_tool = look
        await bench.start()
        assert seen == sorted(seen) and seen[0] >= 1 and seen[-1] > seen[0]
    asyncio.run(check())


def test_going_back_to_the_built_in_loop_ends_a_waiting_case():
    async def check():
        bench = ServiceBench()
        case = await bench.start()
        bench.runner = Runner(bench.record, bench.store, ScriptedModel())
        case = await bench.decide(case)
        assert case["state"] == "stopped" and "isn't in use any more" in case["summary"] and case["matches"] == {}
    asyncio.run(check())


def test_the_app_looks_for_cases_left_behind_when_it_starts(app_with_service, monkeypatch):
    make, _ = app_with_service
    looked = []

    async def look(self):
        looked.append(self)
    monkeypatch.setattr(ServiceRunner, "stop_left_behind", look)
    with make() as client:
        client.get("/api/health")
        assert len(looked) == 1


# The settings

@pytest.mark.parametrize("url, app_key, pass_key, named", [
    (URL, "", "", ["AGENT_SERVICE_APP_KEY", "AGENT_SERVICE_PASS_KEY"]), ("", APP_KEY, PASS_KEY, ["AGENT_SERVICE_URL"]),
    (URL, APP_KEY, " \n", ["AGENT_SERVICE_PASS_KEY"]), (URL, "too-short", PASS_KEY, ["AGENT_SERVICE_APP_KEY"]),
    ("http://agents.example.com", APP_KEY, PASS_KEY, ["AGENT_SERVICE_URL"]),
])
def test_half_a_setup_is_not_used(url, app_key, pass_key, named, caplog):
    assert access(url, app_key, pass_key) is None
    assert all(name in caplog.text for name in named) and "built-in loop" in caplog.text
    assert not any(value.strip() and value in caplog.text for value in (url, app_key, pass_key))


def test_no_setup_is_fine(caplog):
    assert access("", "", "") is None and not caplog.text
    assert access("https://agents.example.com/", APP_KEY + "\n", PASS_KEY) == ("https://agents.example.com", APP_KEY, PASS_KEY)


# In the app

@pytest.fixture
def app_with_service(tmp_path, monkeypatch):
    """The combined app with the service, and the service."""
    fake = FakeService(ScriptedModel())
    monkeypatch.setattr(agents, "ServiceClient", lambda url, key: ServiceClient(url, key, fake.transport))
    for name, value in (("URL", URL), ("APP_KEY", APP_KEY), ("PASS_KEY", PASS_KEY)):
        monkeypatch.setattr(agent_settings, f"AGENT_SERVICE_{name}", value)
    (tmp_path / "index.html").write_text("<title>CarePath</title>")
    monkeypatch.setattr(combined_settings, "FRONTEND_DIST", str(tmp_path))

    def make():
        fake.app = create_combined_app()
        return TestClient(fake.app, base_url="http://localhost")
    return make, fake


def test_a_case_through_the_api(app_with_service):
    make, fake = app_with_service
    with make() as client:
        sign_in(client, prefix="/api")
        case = client.post("/api/agents/cases", json={"scenario": "hemoglobin-code"}).json()
        assert case["state"] == "waiting" and case["loop"] == MULTIPAAS and all(e["ok"] for e in case["pending"]["evidence"])
        assert not {"visitor", "messages", "raw", "queue", "run_id"} & set(case)
        assert [i["kind"] for i in client.get("/api/agents/queue").json()["items"]] == ["approval"]
        decision = {"action_id": case["pending"]["id"], "approve": True}
        done = client.post(f"/api/agents/cases/{case['id']}/decision", json=decision).json()
        assert (done["state"], done["outcome"], done["confirmed"], done["right"]) == ("done", "fixed", True, True)
        assert client.get(f"/api/agents/cases/{case['id']}").json() == done
        assert client.post(f"/api/agents/cases/{case['id']}/decision", json=decision).status_code == 409
        assert client.get("/api/agents/queue").json()["open"] == 0
        client.put("/api/agents/controls", json={"tools": {"add_code_match": "off"}})
        assert client.post("/api/agents/cases", json={"scenario": "hemoglobin-code"}).json()["outcome"] == "handed_over"
        assert fake.asked[-1][0] == "GET" and [a[2].get("tools") for a in fake.asked if a[1] == "start"] == [None, {"add_code_match": "off"}]


def test_opening_the_page_wakes_the_service(app_with_service):
    make, fake = app_with_service
    with make() as client:
        sign_in(client, prefix="/api")
        assert client.get("/api/agents/results").status_code == 200 and fake.woken == 0
        assert client.get("/api/agents/scenarios").status_code == 200
        client.get("/api/agents/results")  # Lets the call in the background end
        assert fake.woken == 1 and not fake.asked


@pytest.mark.parametrize("mode, model", [("mock", "scripted"), ("hosted", "the agent service's own")])
def test_the_page_does_not_call_the_services_model_a_script(app_with_service, monkeypatch, mode, model):
    """On AWS the app itself has no token for a model, and the agent service has one of its own."""
    make, _ = app_with_service
    with make() as client:
        sign_in(client, prefix="/api")
        monkeypatch.setattr("features.agents.settings.DEFAULT_LLM_MODE", mode)
        assert client.get("/api/agents/scenarios").json()["model"] == model


def test_without_the_setting_there_are_no_tools(combined_client, db_client):
    body = b'{"arguments": {}}'
    for client in (combined_client, db_client):
        answer = client.post("/agent-tools/check", content=body, headers={"Authorization": f"Bearer {make_pass('check', body, 'x')}"})
        assert (answer.status_code, answer.json()) == (404, {"error": "Not found"})


def test_the_gate_lets_only_the_signed_calls_through(app_with_service, monkeypatch):
    make, _ = app_with_service
    monkeypatch.setattr(combined_settings, "ENVIRONMENT", "staging")
    monkeypatch.setattr(combined_settings, "GATE_PASSWORD", PASSWORD)
    with make() as client:
        client.auth = ("carepath", PASSWORD)
        sign_in(client, prefix="/api")
        case = client.post("/api/agents/cases", json={"scenario": "hemoglobin-code"}).json()
        assert case["state"] == "waiting"  # So the service reached the tools without the password
        client.auth = None
        assert client.post("/agent-model/chat/completions", content=b"{}").json() == {"error": {"message": "Wrong key"}}
        assert client.post("/agent-tools/check", content=b"{}").json() == {"error": "Wrong pass"}
        for method, path in (("GET", "/agent-tools/check"), ("OPTIONS", "/agent-tools/check"), ("POST", "/agent-tools/"), ("POST", "/agent-tools"),
                             ("POST", "/agent-tools/check/x"), ("POST", "/agent-tools/../api/agents/cases"), ("POST", "/agent-tools/%2e%2e/api"),
                             ("POST", "/api/agents/cases"), ("POST", "/api/agent-tools/check"), ("POST", "//agent-tools/check"), ("GET", "/agent-model/chat/completions"),
                             ("POST", "/agent-model/chat/completions/"), ("POST", "/agent-model/chat"), ("GET", "/")):
            answer = client.request(method, path)
            assert answer.status_code == 401 and answer.text == "This copy of CarePath needs a password.", (method, path)


# The scripted model for the service

ASK = "/agent-model/chat/completions"
KEY = {"Authorization": f"Bearer {APP_KEY}"}


def ask_model(client, *more, headers=KEY, finish=("finish",)):
    messages = [{"role": "system", "content": "Rules"}, {"role": "user", "content": "Where is order F1A2B3C?"}, *more]
    tools = [{"type": "function", "function": {"name": name}} for name in (*FILE, *finish)]
    return client.post(ASK, json={"model": "scripted", "messages": messages, "tools": tools}, headers=headers)


def said(answer):
    call, = answer.json()["choices"][0]["message"]["tool_calls"]
    return call["function"]["name"], json.loads(call["function"]["arguments"])


def test_the_service_can_ask_the_scripted_model(app_with_service):
    make, _ = app_with_service

    def used(name, content):
        return ({"role": "assistant", "content": None, "tool_calls": [{"id": "1", "type": "function", "function": {"name": name, "arguments": "{}"}}]},
                {"role": "tool", "tool_call_id": "1", "content": content})
    with make() as client:
        first = ask_model(client)
        assert said(first) == ("find_messages", {"order": "F1A2B3C"}) and first.json()["usage"]["cost"] == 0  # It reads the order
        name, args = said(ask_model(client, *used("find_messages", '{"messages": []}')))
        assert name == "finish" and set(args) == {"outcome", "answer"} and args["outcome"] == "handed_over"
        for refusal in ("The app's own check doesn't agree", '"text"', '["list"]'):  # Not always JSON, or not an object
            assert said(ask_model(client, *used("finish", refusal)))[1]["outcome"] == "handed_over"


def test_the_scripted_model_is_only_for_the_service(app_with_service, monkeypatch):
    make, _ = app_with_service
    with make() as client:
        for headers in ({}, {"Authorization": f"Bearer {PASS_KEY}"}, {"Authorization": f"Basic {APP_KEY}"}, {"Authorization": "Bearer "}):
            assert ask_model(client, headers=headers).status_code == 401
        for body in (b"no json", b"[]", b"{}", b'{"messages": [], "tools": [1]}', b'{"messages": "abc", "tools": []}'):
            assert client.post(ASK, content=body, headers=KEY).status_code == 400, body
        assert client.post(ASK, content=b"x" * (1024 * 1024 + 1), headers=KEY).status_code == 413
    monkeypatch.setattr(agent_settings, "HF_API_TOKEN", "hf_made_up")
    monkeypatch.setattr(agent_settings, "DEFAULT_LLM_MODE", "hosted")
    with make() as client:  # With a real model there is none
        assert ask_model(client).status_code == 404


def test_without_the_service_there_is_no_scripted_model(combined_client):
    assert ask_model(combined_client).status_code == 404


# The check after a deploy

@pytest.fixture
def check_agents(monkeypatch):
    """Runs scripts/check_agents.py against a test client."""
    from scripts import check_agents as script

    def run(client, target="cloudrun"):
        monkeypatch.setattr(script.httpx, "Client", lambda **_: nullcontext(client))
        monkeypatch.setattr(script.time, "sleep", lambda _: None)
        monkeypatch.setattr("sys.argv", ["check_agents.py", "http://localhost", target])
        return script.main()
    return run


def test_the_check_after_a_deploy(app_with_service, check_agents, capsys):
    make, fake = app_with_service
    with make() as client:
        assert check_agents(client) == 0 and f"both have version {AGENT_VERSION}" in capsys.readouterr().out
        fake.troubles = [503] * 3
        assert check_agents(client) == 0 and "Try 1 of 2: The agent service didn't take the case" in capsys.readouterr().out
        fake.version = "2-older"
        assert check_agents(client) == 1 and "the agent service has 2-older" in capsys.readouterr().out
        fake.troubles = [503] * 9
        assert check_agents(client) == 1 and "did not pass its check" in capsys.readouterr().out


def test_the_check_notices_a_scripted_case_that_ends_wrong(app_with_service, check_agents, capsys):
    make, fake = app_with_service

    async def broken(name):
        if name == "check":
            raise httpx.ConnectError("no")
    with make() as client:
        fake.before_tool = broken
        client.app.state.agents.most = 0.5
        assert check_agents(client) == 1 and "didn't end right" in capsys.readouterr().out


def test_the_check_notices_an_app_without_its_service(combined_client, check_agents, capsys, monkeypatch, tmp_path):
    assert check_agents(combined_client) == 1 and "uses its own loop" in capsys.readouterr().out
    # A deployment that never had one
    (tmp_path / "deploy").mkdir()
    (tmp_path / "deploy" / "targets.json").write_text('{"plain": {"enabled": true}}')
    monkeypatch.setattr("scripts.check_agents.ROOT", tmp_path)
    assert check_agents(combined_client, "plain") == 0 and "no agent service to check" in capsys.readouterr().out
