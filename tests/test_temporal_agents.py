"""
This repository's agent service: its real API and workflow on a Temporal dev server, with the app's real tools and the scripted model.

The dev server is downloaded once by the temporalio library. Without it the tests are skipped on a computer, and fail in CI.
"""
import asyncio
import json
import os
import uuid

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import Worker

from features.agents.model import Call, ModelError, Reply, ScriptedModel
from features.agents.runner import MULTIPAAS
from features.agents.scenarios import BY_ID, SCENARIOS
from features.agents.service_client import ServiceClient, access
from features.agents.service_file import AGENT_VERSION
from features.agents.service_runner import ServiceRunner
from features.agents.service_tools import AgentTools, router
from features.patient_record.record import OBSERVATIONS
from service_agents import api as agents_api
from service_agents.activities import Activities
from service_agents.config import Settings
from service_agents.workflow import MEMO_BYTES, CaseWorkflow, for_memo
from tests.fake_agent_service import APP_KEY, PASS_KEY
from tests.test_agent_service import shape
from tests.test_agents import Bench

HEADERS = {"Authorization": f"Bearer {APP_KEY}", "X-Org-Id": "carepath"}


@pytest.fixture(scope="module")
def server():
    """One Temporal dev server for the file, and the event loop that everything here runs on."""
    loop = asyncio.new_event_loop()
    try:
        env = loop.run_until_complete(WorkflowEnvironment.start_local(namespace="carepath"))
    except Exception as error:
        loop.close()
        if os.environ.get("CI") == "true":
            raise
        pytest.skip(f"No Temporal dev server: {error}")
    yield loop, env.client
    loop.run_until_complete(env.shutdown())
    loop.close()


@pytest.fixture(autouse=True)
def quick(monkeypatch):
    monkeypatch.setattr(ServiceRunner, "look_every", 0.05)
    monkeypatch.setattr(agents_api, "LOOK_EVERY", 0.05)
    monkeypatch.setattr("features.agents.service_client.WAITS", (0, 0))


class Shaky(httpx.AsyncBaseTransport):
    """The way to the app's tools. It can lose answers, after the app did what was asked."""

    def __init__(self, app):
        self.inner, self.lose, self.down, self.sent = httpx.ASGITransport(app), {}, set(), []

    async def handle_async_request(self, request):
        tool = request.url.path.rsplit("/", 1)[1]
        self.sent.append((tool, request.headers["authorization"]))
        if tool in self.down:
            raise httpx.ConnectError("no")
        answer = await self.inner.handle_async_request(request)
        if self.lose.get(tool):
            self.lose[tool] -= 1
            raise httpx.ReadError("cut off")
        return answer


class TemporalBench(Bench):
    """A bench whose version 2 cases run on this repository's service."""

    def __init__(self, client, model=None, app_settings=None, **settings):
        super().__init__(**(app_settings or {}))
        self.client = client
        self.settings = Settings(**{
            "AGENTS_APP_KEY": APP_KEY, "AGENTS_PASS_KEY": PASS_KEY, "AGENTS_TOOLS_URL": "http://carepath/agent-tools",
            "TASK_QUEUE": uuid.uuid4().hex, "AGENTS_RETRY_SECONDS": 0.02, "AGENTS_RUNS_PER_MINUTE": 1000, "AGENTS_RUNS_PER_DAY": 100000,
            **settings})
        self.api = agents_api.create_app(self.settings, client)
        self.api.state.cases = agents_api.Cases(self.settings, client)  # As its start would
        transport = httpx.ASGITransport(self.api)
        self.runner = ServiceRunner(self.record, self.store, ScriptedModel(), service=ServiceClient("http://localhost:1", APP_KEY, transport))
        self.http = httpx.AsyncClient(transport=transport, base_url="http://agents", headers=HEADERS)
        tools = FastAPI()
        tools.include_router(router)

        async def controls(visitor):
            return self.controls
        tools.state.agent_tools = AgentTools(PASS_KEY, self.record, self.store, controls)
        self.tools = Shaky(tools)
        self.activities = Activities(self.settings, model or ScriptedModel(), self.tools)

    def worker(self):
        """No cache, so that a new worker replays the history, as one in another process does."""
        return Worker(self.client, task_queue=self.settings.TASK_QUEUE, workflows=[CaseWorkflow],
                      activities=[self.activities.ask_model, self.activities.call_tool], max_cached_workflows=0)

    async def of(self, case, wait=0):
        answer = await self.http.get(f"/v1/runs/{case['run_id']}", params={"wait": wait})
        assert answer.status_code == 200, answer.text
        return answer.json()

    async def post(self, message="Where is the result of order F1A2B3?", request=None, **more):
        body = {"request_id": request or uuid.uuid4().hex, "agent": "clinic_service", "user_id": "someone", "message": message, **more}
        return await self.http.post("/v1/runs", json=body)

    async def ended(self, id):
        run = {"status": "running"}
        while run["status"] in ("running", "waiting_for_approval"):
            await asyncio.sleep(0.05)
            run = (await self.http.get(f"/v1/runs/{id}", params={"wait": 5})).json()
        return run

    async def once(self, case):
        """The change was made once: one replay, one match, and the record confirms it."""
        assert (case["state"], case["outcome"], case["confirmed"], case["right"]) == ("done", "fixed", True, True)
        tools = [s["tool"] for s in case["steps"] if s["kind"] == "tool" and not s.get("refused")]
        assert tools.count("add_code_match") == 1 and tools.count("replay_message") == 1
        assert len(await self.store.find(OBSERVATIONS, {"order": case["order"]})) == 1


def run(server, test):
    loop, client = server
    loop.run_until_complete(asyncio.wait_for(test(client), 30))


# The same as the built-in loop

@pytest.mark.parametrize("scenario", [s.id for s in SCENARIOS])
def test_each_case_ends_as_with_the_built_in_loop(server, scenario):
    async def check(client):
        bench = TemporalBench(client)
        async with bench.worker():
            case = await bench.finish(scenario)
        other = await Bench().finish(scenario)
        assert (case["state"], case["outcome"], case["right"], case["loop"]) == ("done", BY_ID[scenario].ends, True, MULTIPAAS)
        assert (case["agent_version"], case["model"]) == (AGENT_VERSION, "scripted")
        fields = ["said", "approvals", "approvals_refused", "refused_claims", "model", "false_success", "blocked", "matches"]
        # A lost answer is asked for again here, so the model never hears of it
        if scenario != "lost-answer":
            fields.append("model_calls")
            assert shape(case) == shape(other)
        for field in fields:
            assert case[field] == other[field], field
    run(server, check)


# Waiting for a person

def test_a_waiting_case_survives_its_worker(server):
    async def check(client):
        bench = TemporalBench(client)
        async with bench.worker():
            case = await bench.start()
        assert case["state"] == "waiting"
        kept = await bench.of(case)  # No worker runs
        assert (kept["status"], kept["approval"]["tool"], kept["engine"]) == ("waiting_for_approval", "add_code_match", "temporal")
        assert kept["approval"]["id"] == case["pending"]["id"] and kept["steps"]
        async with bench.worker():
            await bench.once(await bench.decide(case))
    run(server, check)


def test_a_decision_while_no_worker_runs_counts_once_it_is_back(server):
    async def check(client):
        bench = TemporalBench(client)
        async with bench.worker():
            case = await bench.start()
        approval = case["pending"]["id"]
        deciding = asyncio.create_task(bench.decide(dict(case)))
        while (await bench.of(case))["status"] != "running":
            await asyncio.sleep(0.02)
        assert (await bench.of(case))["approval"] is None
        again = await bench.http.post(f"/v1/runs/{case['run_id']}/decision", json={"approval_id": approval, "approve": False, "by": "Other"})
        assert again.status_code == 409 and not deciding.done()
        async with bench.worker():
            await bench.once(await deciding)
    run(server, check)


def test_a_refused_approval_changes_nothing(server):
    async def check(client):
        bench = TemporalBench(client)
        async with bench.worker():
            case = await bench.decide(await bench.start(), False)
        assert (case["outcome"], case["right"], case["matches"], case["approvals_refused"]) == ("handed_over", True, {}, 1)
    run(server, check)


def test_only_the_waiting_action_can_be_decided_and_only_once(server):
    async def check(client):
        bench = TemporalBench(client)
        async with bench.worker():
            case = await bench.start()
            url, approval = f"/v1/runs/{case['run_id']}/decision", case["pending"]["id"]
            wrong = await bench.http.post(url, json={"approval_id": "another", "approve": True, "by": "Script"})
            assert wrong.status_code == 409
            # Also past the API, the workflow takes no other one
            await client.get_workflow_handle(case["run_id"]).signal("decide", args=["another", True, "Script", "2000-01-01T00:00:00+00:00"])
            await asyncio.sleep(0.2)
            assert (await bench.of(case))["status"] == "waiting_for_approval"
            await bench.once(await bench.decide(case))
            late = await bench.http.post(url, json={"approval_id": approval, "approve": True, "by": "Script"})
            assert late.status_code == 409
    run(server, check)


def test_nobody_decides_in_time(server):
    async def check(client):
        bench = TemporalBench(client, AGENTS_APPROVAL_HOURS=1 / 3600)
        async with bench.worker():
            case = await bench.start()
            ended = await bench.ended(case["run_id"])
        assert (ended["status"], ended["reason"], ended["approval"]) == ("stopped", "Nobody decided in time", None)
    run(server, check)


@pytest.mark.parametrize("worker", [True, False])
def test_a_waiting_case_can_be_stopped(server, worker):
    async def check(client):
        bench = TemporalBench(client)
        async with bench.worker():
            case = await bench.start()
        stop = asyncio.create_task(bench.http.post(f"/v1/runs/{case['run_id']}/stop", json={"by": "carepath"}, params={"wait": 10 if worker else 0}))
        if not worker:
            assert (await stop).status_code == 200
        async with bench.worker():
            ended = (await stop).json() if worker else await bench.ended(case["run_id"])
        assert (ended["status"], ended["reason"]) == ("stopped", "Stopped by carepath")
        assert case["run_id"] and not await bench.record.order(case["order"])
    run(server, check)


def test_a_running_case_stops_between_steps(server):
    class Slow(ScriptedModel):
        async def reply(self, messages, tools):
            await asyncio.sleep(0.3)
            return await super().reply(messages, tools)

    async def check(client):
        bench = TemporalBench(client, Slow())
        async with bench.worker():
            id = (await bench.post()).json()["id"]
            assert (await bench.http.post(f"/v1/runs/{id}/stop", json={"by": "carepath"})).status_code == 200
            ended = await bench.ended(id)
            again = await bench.http.post(f"/v1/runs/{id}/stop", json={"by": "carepath"})  # Stopping what has ended changes nothing
        assert (ended["status"], ended["reason"]) == ("stopped", "Stopped on request") and ended["model_calls"] <= 1
        assert again.status_code == 200 and again.json() == ended
    run(server, check)


# Not twice

def test_starting_twice_gives_the_same_run(server):
    async def check(client):
        bench = TemporalBench(client)
        first = await bench.post(request="twice")
        both = await asyncio.gather(bench.post(request="twice"), bench.post(request="twice"))
        assert [a.status_code for a in (first, *both)] == [200] * 3 and {a.json()["id"] for a in (first, *both)} == {"case-twice"}
        assert first.json()["status"] == "running" and first.json()["created_at"] == both[0].json()["created_at"]
        for other in ({"message": "Something else"}, {"user_id": "another"}):
            assert (await bench.post(request="twice", **other)).status_code == 409
        async with bench.worker():
            await bench.ended("case-twice")
        assert (await bench.post(request="twice")).json()["status"] == "done"  # Also after it has ended
    run(server, check)


@pytest.mark.parametrize("tool", ["replay_message", "add_code_match"])
def test_a_tool_call_that_fails_twice_changes_nothing_twice(server, tool):
    async def check(client):
        bench = TemporalBench(client)
        bench.tools.lose[tool] = 2
        async with bench.worker():
            case = await bench.finish()
        await bench.once(case)
        passes = [header for name, header in bench.tools.sent if name == tool]
        assert len(passes) == 3 and len({jwt_claims(p)["key"] for p in passes}) == 1
    run(server, check)


def jwt_claims(header):
    import jwt

    return jwt.decode(header.split()[1], options={"verify_signature": False})


def test_a_change_without_an_answer_is_not_called_done_or_undone(server):
    async def check(client):
        bench = TemporalBench(client)
        bench.tools.down.add("replay_message")
        async with bench.worker():
            case = await bench.finish()
        step = next(s for s in case["steps"] if s.get("tool") == "replay_message")
        assert "may or may not have happened" in step["result"]["error"] and not step.get("refused")
        assert [name for name, _ in bench.tools.sent].count("replay_message") == 3 and case["outcome"] == "handed_over"
    run(server, check)


# Trouble and limits

@pytest.mark.parametrize("transient, asked", [(True, 4), (False, 1)])
def test_the_model_is_down(server, transient, asked):
    class Down(ScriptedModel):
        calls = 0

        async def reply(self, messages, tools):
            Down.calls += 1
            raise ModelError("The model did not answer", transient=transient)

    async def check(client):
        bench = TemporalBench(client, Down())
        async with bench.worker():
            case = await bench.start()
        assert (case["state"], case["summary"], case["model_failed"]) == ("stopped", "The model couldn't be reached.", True)
        assert Down.calls == asked and (await bench.of(case))["status"] == "failed"
    run(server, check)


class Stubborn(ScriptedModel):
    """Asks the same again, whatever it's told."""

    def __init__(self, name="search_help", arguments='{"query": "codes"}', cost=0.0):
        self.call, self.cost, self.offered = (name, arguments), cost, []

    async def reply(self, messages, tools):
        self.offered.append([t["function"]["name"] for t in tools])
        return Reply("", [Call(f"c{len(messages)}", *self.call)] if self.call[0] else [], cost_usd=self.cost)


@pytest.mark.parametrize("model, settings, calls, reason, rule", [
    (Stubborn(), {}, 4, "It stopped at its limit of 4 model calls.", "Refused: the same question again"),
    (Stubborn(cost=0.006), {}, 2, "It stopped at its limit of $0.01.", "Refused: the same question again"),
    (Stubborn("delete_patient", "{}"), {}, 4, "It stopped at its limit of 4 model calls.", "Refused: unknown tool"),
    (Stubborn("read_message", "not json"), {}, 4, "It stopped at its limit of 4 model calls.", "Refused: wrong arguments"),
    (Stubborn(None), {}, 3, "It stopped using its tools, so the case was closed.", None),
], ids=["repeats", "money", "unknown tool", "wrong arguments", "no tool"])
def test_the_limits_hold(server, model, settings, calls, reason, rule):
    async def check(client):
        model.offered.clear()
        bench = TemporalBench(client, model, AGENTS_MODEL_CALLS_PER_RUN=4, **settings)
        async with bench.worker():
            case = await bench.start()  # A case of the app's, so that the tools answer
        ended = await bench.of(case)
        assert (ended["status"], ended["model_calls"], ended["reason"]) == ("stopped", calls, reason)
        rules = [s["rule"] for s in ended["steps"] if s["kind"] == "tool"]
        assert (rules[-1] == rule if rule else not rules), rules
        if calls == 4:
            assert model.offered[-1] == ["finish"]  # Its last calls can only end the case
    run(server, check)


@pytest.mark.parametrize("limit", ["AGENTS_RUNS_PER_MINUTE", "AGENTS_RUNS_PER_DAY"])
def test_runs_are_limited(server, limit):
    async def check(client):
        # Today's count is of all runs of this server, those of other tests too
        bench = TemporalBench(client, **{limit: 2 if "MINUTE" in limit else 0})
        if "MINUTE" in limit:
            assert [(await bench.post(request=f"limit-{n}")).status_code for n in (1, 2, 3, 1)] == [200, 200, 429, 200]
        else:
            assert (await bench.post()).status_code == 429
    run(server, check)


# Who may ask, and what

def test_only_the_app_gets_in(server):
    async def check(client):
        bench = TemporalBench(client)
        for headers in ({}, {**HEADERS, "Authorization": "Bearer " + "x" * 40}, {**HEADERS, "X-Org-Id": "shop"},
                        {**HEADERS, "Authorization": f"Basic {APP_KEY}"}):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(bench.api), base_url="http://agents", headers=headers) as http:
                assert (await http.post("/v1/runs", json={})).status_code == 401
                assert (await http.get("/v1/runs/case-x")).status_code == 401
                health = await http.get("/api/health")  # Needs no key
                assert health.status_code == 200 and health.json()["temporal"] is True
                assert (await http.get("/api/ready")).status_code == 200
                assert (await http.get("/docs")).status_code == (await http.get("/openapi.json")).status_code == 404
        assert (await bench.http.get("/v1/runs/case-nothing")).status_code == 404
        assert (await bench.http.get("/v1/runs/nonsense")).status_code == 404
        assert (await bench.http.post("/v1/runs", content=b"x" * (64 * 1024 + 1))).status_code == 413
        for wrong in ({"message": "x" * 4001}, {"agent": "another"}, {"tools": {"nothing": "off"}}, {"tools": {"finish": "on"}},
                      {"request": "with a space"}, {"more": 1}):
            assert (await bench.post(**wrong)).status_code == 422, wrong
    run(server, check)


def test_without_temporal_it_says_so():
    settings = Settings(AGENTS_APP_KEY=APP_KEY, AGENTS_PASS_KEY=PASS_KEY, AGENTS_TOOLS_URL="http://x", TEMPORAL_ADDRESS="127.0.0.1:1")
    with TestClient(agents_api.create_app(settings)) as http:
        health = http.get("/api/health")
        assert health.status_code == 200 and health.json()["temporal"] is False
        assert http.get("/api/ready").status_code == 503
        assert http.get("/v1/runs/case-x", headers=HEADERS).status_code == 503


@pytest.mark.parametrize("name", ["AGENTS_APP_KEY", "AGENTS_PASS_KEY"])
def test_it_does_not_start_with_a_short_key(name):
    with pytest.raises(ValueError) as error:
        Settings(**{"AGENTS_APP_KEY": APP_KEY, "AGENTS_PASS_KEY": PASS_KEY, "AGENTS_TOOLS_URL": "http://x", name: "short-secret"})
    assert name in str(error.value) and "short-secret" not in str(error.value)


def test_only_a_very_long_run_is_cut_for_the_memo():
    small = {"steps": [{"text": "x" * 600}]}
    assert for_memo(small) is small
    big = {"steps": [{"result": {"text": "x" * 1000}} for _ in range(200)], "n": 1}
    kept = for_memo(big)
    assert len(json.dumps(kept)) < MEMO_BYTES * 2 and len(big["steps"][0]["result"]["text"]) == 1000 and kept["n"] == 1


@pytest.mark.parametrize("url, allowed", [
    ("http://agents.carepath.svc.cluster.local:8003", True), ("http://x.svc.cluster.local", True),
    ("http://x.svc.cluster.local.evil.com", False), ("http://svc.cluster.local", False), ("http://evilsvc.cluster.local", False),
    ("http://x.svc.cluster.local@evil.com", False), ("http://evil.com/x.svc.cluster.local", False), ("http://agents.example.com", False),
])
def test_plain_http_only_stays_inside(url, allowed):
    assert bool(access(url, APP_KEY, PASS_KEY)) == allowed


