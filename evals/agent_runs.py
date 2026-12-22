"""Record runs of the clinic service agent: every test case, on every version, several times.

    HF_API_TOKEN=... python evals/agent_runs.py --repeat 5 --save

Each run gets a new, empty copy of the app's data, so runs can't affect each other. A script plays the person who approves:
it approves only the right match. A run that the provider cuts short, because it's busy or down, says nothing about the agent, so
it's done again, and the file says how many those were. An answer that can't be read counts as the agent's failure. Without --save it only prints the totals. With it, the console
shows the new runs.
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

from features.agents import settings  # noqa: E402
from features.agents.model import HostedModel, ScriptedModel  # noqa: E402
from features.agents.results import FILE, public, results  # noqa: E402
from features.agents.runner import VERSIONS, Runner, normal_controls  # noqa: E402
from features.agents.scenarios import BY_ID, SCENARIOS  # noqa: E402
from features.patient_record.record import CAREPATH, PatientRecord  # noqa: E402
from features.patient_record.resources import patient  # noqa: E402
from features.patient_record.synthetic import CHILDREN  # noqa: E402
from service_db_api.config import settings as db_settings  # noqa: E402
from service_db_api.db.memory import MemoryStore  # noqa: E402


async def controls():
    return normal_controls()


async def run_once(model, scenario, version):
    store = MemoryStore(db_settings.SYNTHETIC_DATA_DIR)
    record = PatientRecord(store)
    for child in CHILDREN:
        await record.add_patient(patient(child.mrn, child.family, child.given, child.birth_date, child.sex), CAREPATH)
    runner = Runner(record, store, model)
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
    parser.add_argument("--model", default=settings.AGENT_MODEL)
    parser.add_argument("--effort", default=settings.AGENT_REASONING_EFFORT, help="none: without thinking")
    parser.add_argument("--scripted", action="store_true", help="use the scripted stand-in: no network and no cost")
    parser.add_argument("--out", type=Path, default=FILE, help="where --save writes")
    parser.add_argument("--save", action="store_true", help=f"write {FILE.name}, which the console shows")
    parser.add_argument("--at-once", type=int, default=20, help="more than this overloads the provider and skews the times")
    args = parser.parse_args()
    if args.save and args.scripted:
        parser.error("Only runs of a real model are shown in the console")

    model = ScriptedModel() if args.scripted else HostedModel(args.model, settings.HF_API_TOKEN, args.effort)
    gate = asyncio.Semaphore(args.at_once)

    cut_short = []

    async def one(scenario, version):
        async with gate:
            for _ in range(5):
                run = await run_once(model, scenario, version)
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
    data = {"recorded_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "cut_short": {"runs": len(cut_short), "cost_usd": round(sum(cut_short), 6)},
            "runs": [{**public(run), "approvals_refused": run["approvals_refused"]} for run in runs]}
    show(data)
    print(f"\nDone again because the provider cut them short: {len(cut_short)} (${sum(cut_short):.4f}, not in the totals)")
    if args.save:
        for step in (step for run in data["runs"] for step in run["steps"] if step.get("tool") == "search_help"):
            for passage in (step["result"] or {}).get("passages", []):
                passage["text"] = passage["text"][:120] + "…"  # The pages are in the app, so don't repeat them in every run
        lines = ",\n".join(json.dumps(run, ensure_ascii=False, separators=(",", ":")) for run in data["runs"])
        args.out.write_text(f'{{"recorded_at": "{data["recorded_at"]}", "cut_short": {json.dumps(data["cut_short"])}, "runs": [\n{lines}\n]}}\n', encoding="utf-8")
        print(f"\nSaved {len(runs)} runs, {args.out.stat().st_size // 1024} KB")


if __name__ == "__main__":
    asyncio.run(main())
