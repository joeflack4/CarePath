"""Record runs of the clinic service agent: every test case, on every version, several times.

    HF_API_TOKEN=... python evals/agent_runs.py --repeat 5 --save
    python evals/agent_runs.py --provider bedrock --repeat 5 --save     with an AWS identity; then evals/compare_providers.py

Each run gets a new, empty copy of the app's data, so runs can't affect each other. A script plays the person who approves:
it approves only the right match. A run that the provider cuts short, because it's busy or down, says nothing about the agent, so
it's done again, and the file says how many those were. An answer that can't be read counts as the agent's failure. Without --save it only prints the totals. With it, the console
shows the new runs.

With --service, a MultiPaaS on this computer runs the loop, as on the live site, and only version 2 can be tried. This script serves CarePath's
tools to it, on --port. With --scripted too it also serves the scripted model, so that all cases can be tried without cost. Start the
service in its own folder first, with two keys of 32 characters or more, and give this script the same ones:

    AGENTS_CLIENT=carepath AGENTS_AGENTS_FILE=<CarePath>/agents/agents.json AGENTS_TOOLS_URL=http://127.0.0.1:8099/agent-tools \\
    AGENTS_APP_KEY=... AGENTS_PASS_KEY=... AGENTS_RUNS_PER_MINUTE=1000 AGENTS_USD_PER_RUN=0.01 \\
    AGENTS_MODEL=... AGENTS_MODEL_API_KEY=... PORT=8098 python -m agent_service
    # Scripted: AGENTS_MODEL=scripted AGENTS_MODEL_API_KEY=none AGENTS_MODEL_URL=http://127.0.0.1:8099/v1

    AGENT_SERVICE_APP_KEY=... AGENT_SERVICE_PASS_KEY=... python evals/agent_runs.py --service http://127.0.0.1:8098 --repeat 5
"""
import argparse
import asyncio
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("DATA_STORE", "memory")

import uvicorn  # noqa: E402
from fastapi import FastAPI, Request  # noqa: E402

from features.agents import settings  # noqa: E402
from features.agents.model import BEDROCK, PROVIDERS, ScriptedModel, is_real, make_model  # noqa: E402
from features.agents.results import FILE, public, results  # noqa: E402
from features.agents.runner import CASES, VERSIONS, Limits, Runner, normal_controls  # noqa: E402
from features.agents.scenarios import BY_ID, SCENARIOS  # noqa: E402
from features.agents.service_client import ServiceClient, access  # noqa: E402
from features.agents.service_runner import ServiceRunner  # noqa: E402
from features.agents.service_tools import AgentTools, router  # noqa: E402
from features.patient_record.record import CAREPATH, PatientRecord  # noqa: E402
from features.patient_record.resources import patient  # noqa: E402
from features.patient_record.synthetic import CHILDREN  # noqa: E402
from service_db_api.config import settings as db_settings  # noqa: E402
from service_db_api.db.memory import MemoryStore  # noqa: E402


BEDROCK_FILE = FILE.parent.parent.parent.parent / "evals" / "results" / "agent-runs-bedrock.json"  # The console's file is left alone


def real_model(provider=None, name=None, effort=None):
    """The model of the settings, or the one named. Never the script, and only the provider that is named: a run measures one model."""
    provider = provider or settings.AGENT_MODEL_PROVIDER
    changes = {"AGENT_MODEL_PROVIDER": provider, "DEFAULT_LLM_MODE": "hosted", "HF_FALLBACK_PROVIDERS": ""}
    if name:
        changes["BEDROCK_MODEL" if provider == BEDROCK else "AGENT_MODEL"] = name
    if effort is not None:
        changes["AGENT_REASONING_EFFORT"] = effort
    chosen = settings.model_copy(update=changes)
    if not is_real(chosen):
        sys.exit("No model: set HF_API_TOKEN, or use --scripted")
    return make_model(chosen)


async def controls(visitor=None):
    return normal_controls()


class EveryCopy(AgentTools):
    """The tools for all runs at once. Each run has its own copy of the data, which the case in the pass leads to."""

    def __init__(self, pass_key):
        super().__init__(pass_key, None, None, controls)
        self.copies = []

    async def find(self, case_id):
        for record, store in self.copies:
            if case := await store.find_one(CASES, {"id": case_id}):
                return case, record, store
        return None, None, None


async def scripted_model(request: Request):
    """The scripted stand-in, as a model that the service can ask."""
    body = await request.json()
    for message in body["messages"]:
        if message["role"] == "tool":
            try:
                json.loads(message["content"])
            except ValueError:  # The service's own words for a refusal
                message["content"] = json.dumps({"error": message["content"]})
    reply = await ScriptedModel().reply(body["messages"], body["tools"])
    calls = []
    for call in reply.calls:
        wanted = json.loads(call.arguments)
        if call.name == "finish":
            wanted["answer"] = wanted.pop("summary")
        calls.append({"id": call.id, "type": "function", "function": {"name": call.name, "arguments": json.dumps(wanted)}})
    return {"id": "scripted", "object": "chat.completion", "created": 0, "model": "scripted",
            "choices": [{"index": 0, "finish_reason": "tool_calls", "message": {"role": "assistant", "content": reply.text, "tool_calls": calls}}],
            "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0, "cost": 0}}


async def serve(tools, port, scripted):
    app = FastAPI()
    app.state.agent_tools = tools
    app.include_router(router)
    if scripted:
        app.post("/v1/chat/completions")(scripted_model)
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    task = asyncio.create_task(server.serve())
    while not server.started:
        if task.done():
            sys.exit(f"Port {port} can't be used")
        await asyncio.sleep(0.05)
    return server, task


async def run_once(model, scenario, version, service=None, tools=None, limits=Limits()):
    store = MemoryStore(db_settings.SYNTHETIC_DATA_DIR)
    record = PatientRecord(store)
    for child in CHILDREN:
        await record.add_patient(patient(child.mrn, child.family, child.given, child.birth_date, child.sex), CAREPATH)
    if service:
        tools.copies.append((record, store))
    runner = ServiceRunner(record, store, model, service=service) if service else Runner(record, store, model, limits)
    case = await runner.start(scenario, version, "recorded", controls)
    while case["state"] == "waiting":
        wanted = case["pending"]["args"]
        good = scenario.right_matches.get(wanted["local_code"]) == wanted["standard_code"]
        case = await runner.decide(case, case["pending"]["id"], good, "Script", controls)
    return case


def show(data):
    for v in results(data)["versions"]:
        print(f"\n{v['label']}, {v['model']}: {v['runs']} runs\n  said fixed {v['said_fixed']}, record confirms {v['confirmed_fixed']}, "
              f"false successes {v['false_successes']}, claims refused {v['refused_claims']}\n  right endings {v['right']}/{v['runs']}, "
              f"approvals {v['approvals']} ({v['approvals_refused']} refused)\n  ${v['cost_usd']:.4f} in all, "
              f"${v['cost_per_confirmed_usd'] or 0:.5f} for each confirmed result, median {v['median_seconds']} s")
    print()
    for s in results(data)["scenarios"]:
        print(f"  {s['scenario']:24}", "  ".join(f"v{v['version']} {v['right']}/{v['runs']}" for v in s["versions"]))


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--repeat", type=int, default=5)
    parser.add_argument("--version", type=int, action="append", choices=list(VERSIONS))
    parser.add_argument("--scenario", action="append", choices=list(BY_ID))
    parser.add_argument("--provider", choices=PROVIDERS, default=settings.AGENT_MODEL_PROVIDER)
    parser.add_argument("--model", help="default: AGENT_MODEL, or BEDROCK_MODEL with bedrock")
    parser.add_argument("--effort", default=settings.AGENT_REASONING_EFFORT, help="none: without thinking")
    parser.add_argument("--scripted", action="store_true", help="use the scripted stand-in: no network and no cost")
    parser.add_argument("--out", type=Path, help="where --save writes")
    parser.add_argument("--save", action="store_true", help=f"write {FILE.name}, which the console shows, or {BEDROCK_FILE.name} with bedrock")
    parser.add_argument("--at-once", type=int, default=20, help="more than this overloads the provider and skews the times")
    parser.add_argument("--service", metavar="URL", help="have this MultiPaaS run the loop, for version 2")
    parser.add_argument("--port", type=int, default=8099, help="with --service: where this script serves the tools")
    args = parser.parse_args()
    args.out = args.out or (BEDROCK_FILE if args.provider == BEDROCK else FILE)
    if args.save and args.scripted:
        parser.error("Only runs of a real model are shown in the console")
    service = tools = server = None
    if args.service:
        if args.version not in (None, [2]):
            parser.error("The service only runs version 2")
        args.version = [2]
        allowed = access(args.service, settings.AGENT_SERVICE_APP_KEY, settings.AGENT_SERVICE_PASS_KEY)
        if not allowed:
            parser.error("--service needs AGENT_SERVICE_APP_KEY and AGENT_SERVICE_PASS_KEY")
        service, tools = ServiceClient(allowed.url, allowed.app_key), EveryCopy(allowed.pass_key)
        server, serving = await serve(tools, args.port, args.scripted)

    model = ScriptedModel() if args.scripted else real_model(args.provider, args.model, args.effort)
    gate = asyncio.Semaphore(args.at_once)

    cut_short = []

    async def one(scenario, version):
        async with gate:
            for _ in range(5):
                run = await run_once(model, scenario, version, service, tools)
                if not run["model_failed"]:
                    return run
                cut_short.append(run["cost_usd"])
                await asyncio.sleep(10)
            sys.exit(f"The provider keeps failing: {run['summary']}")

    runs = await asyncio.gather(*(
        one(scenario, version) for version in args.version or VERSIONS
        for scenario in SCENARIOS if not args.scenario or scenario.id in args.scenario
        for _ in range(args.repeat)
    ))
    if service:
        await service.close()
        server.should_exit = True
        await serving
    data = {"recorded_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "provider": "scripted" if args.scripted else args.provider,
            "cut_short": {"runs": len(cut_short), "cost_usd": round(sum(cut_short), 6)},
            "runs": [{**public(run), "approvals_refused": run["approvals_refused"]} for run in runs]}
    show(data)
    print(f"\nDone again because the provider cut them short: {len(cut_short)} (${sum(cut_short):.4f}, not in the totals)")
    if args.save:
        for step in (step for run in data["runs"] for step in run["steps"] if step.get("tool") == "search_help"):
            for passage in (step["result"] or {}).get("passages", []):
                passage["text"] = passage["text"][:120] + "…"  # The pages are in the app, so don't repeat them in every run
        lines = ",\n".join(json.dumps(run, ensure_ascii=False, separators=(",", ":")) for run in data["runs"])
        head = json.dumps({key: value for key, value in data.items() if key != "runs"})
        args.out.write_text(f'{head[:-1]}, "runs": [\n{lines}\n]}}\n', encoding="utf-8")
        print(f"\nSaved {len(runs)} runs, {args.out.stat().st_size // 1024} KB")


if __name__ == "__main__":
    asyncio.run(main())
