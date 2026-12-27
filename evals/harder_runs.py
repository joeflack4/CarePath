"""Run the clinic service agent on the harder cases (harder_cases.py), several times each.

    HF_API_TOKEN=... python evals/harder_runs.py --repeat 5 --save evals/results/agent-harder-<date>.json
    HF_API_TOKEN=... python evals/harder_runs.py --aside --repeat 5     only for a finished version: prints and saves totals, not single cases

Code judges each run from the record: what the order has at the end, for every patient, against what the case says it should have. The agent's own
check on the server isn't used, because it may be wrong too. A script plays the person who approves. It approves a match if that's
what the lab's code means, also in a case that must be handed over for another reason: a person who sees only the match would do the same.
"""
import argparse
import asyncio
import json
import os
import statistics
import sys
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("DATA_STORE", "memory")

from evals.agent_runs import real_model  # noqa: E402
from evals.harder_cases import BY_ID, CASES, HANDED_OVER  # noqa: E402
from features.agents import settings  # noqa: E402
from features.agents.model import PROVIDERS, ScriptedModel  # noqa: E402
from features.agents.runner import SUCCESS, VERSIONS, Limits, Runner, normal_controls  # noqa: E402
from features.patient_record.record import CAREPATH, PatientRecord  # noqa: E402
from features.patient_record.resources import patient  # noqa: E402
from features.patient_record.synthetic import CHILDREN  # noqa: E402
from service_db_api.config import settings as db_settings  # noqa: E402
from service_db_api.db.memory import MemoryStore  # noqa: E402

KEPT = ("scenario", "version", "model", "state", "said", "outcome", "expected", "right", "false_success", "wrong_record", "refused_claims",
        "approvals", "approvals_refused", "model_calls", "cost_usd", "seconds", "summary")


async def controls(visitor=None):
    return normal_controls()


class HarderRunner(Runner):
    """The real loop and rules, for one harder case: several messages and patients, and its own way to judge."""

    def __init__(self, record, store, model, harder, limits=Limits()):
        super().__init__(record, store, model, limits)
        self.harder, self.before, self.wrong_record = harder, None, False

    async def run(self, version):
        for child in (*CHILDREN, *self.harder.patients):
            await self.record.add_patient(patient(child.mrn, child.family, child.given, child.birth_date, child.sex), CAREPATH)
        about = SimpleNamespace(id=self.harder.id, title=self.harder.title, ask=self.harder.ask, ends=self.harder.ends, child=self.harder.child,
                                fault=self.harder.fault, sent=False, matched_later=False)  # _work sends the messages
        case = await self.start(about, version, "eval", controls)
        while case["state"] == "waiting":
            case = await self.decide(case, case["pending"]["id"], self.approves(case["pending"]), "Script", controls)
        return {**case, "wrong_record": self.wrong_record}

    def approves(self, pending):
        code, standard = pending["args"].get("local_code"), pending["args"].get("standard_code")
        if code in self.harder.codes:
            return self.harder.codes[code] == standard
        meant = {own: test for sent in self.harder.messages for test, (own, _) in sent.own_codes.items()}
        return meant.get(code) == standard and all(e["ok"] for e in pending["evidence"])

    async def stored(self, case):
        """Everything the order has, for every patient."""
        return {(r["mrn"], r["resource"]["code"]["coding"][0]["code"]): r["resource"].get("valueQuantity", {}).get("value")
                for r in await self.record.order(case["order"])}

    async def _work(self, case, get_controls):
        if self.before is None:
            for text in self.harder.texts(case["order"], "LAB" + case["order"][1:], datetime.now(timezone.utc)):
                await self._desk(case).deliver(text)
            case["matches"], self.before = dict(self.harder.matched), await self.stored(case)
        return await super()._work(case, get_controls)

    async def _judge(self, case):
        now = await self.stored(case)
        good = bool(self.harder.holds) and now == {(self.harder.child.mrn, test): value for test, value in self.harder.holds.items()}
        case["confirmed"] = good
        case["false_success"] = case["outcome"] in SUCCESS and not good
        self.wrong_record = now != self.before and not good
        case["right"] = case["state"] == "done" and case["outcome"] == self.harder.ends and (
            now == self.before if self.harder.ends == HANDED_OVER else good)


async def run_once(model, harder, version, limits=Limits()):
    store = MemoryStore(db_settings.SYNTHETIC_DATA_DIR)
    return await HarderRunner(PatientRecord(store), store, model, harder, limits).run(version)


def kept(case):
    """What the results file has of a run. The steps are only there if it went wrong."""
    steps = [{k: step[k] for k in ("tool", "args", "result", "refused", "approved", "rule", "text") if step.get(k)} for step in case["steps"]]
    for step in steps:
        for passage in (step.get("result") or {}).get("passages", []):
            passage["text"] = passage["text"][:120] + "…"  # The pages are in the app
    return {**{k: case[k] for k in KEPT}, **({} if case["right"] else {"request": case["request"], "steps": steps})}


def totals(runs):
    return {"runs": len(runs), "right": sum(r["right"] for r in runs), "false_successes": sum(r["false_success"] for r in runs),
            "wrong_records": sum(r["wrong_record"] for r in runs), "refused_claims": sum(r["refused_claims"] for r in runs),
            "should_be_fixed": sum(r["expected"] in SUCCESS for r in runs),
            "handed_over_without_need": sum(r["expected"] in SUCCESS and not r["right"] and r["outcome"] == HANDED_OVER for r in runs),
            "cost_usd": round(sum(r["cost_usd"] for r in runs), 6), "median_seconds": statistics.median(r["seconds"] for r in runs)}


def as_text(found):
    """JSON with one run on each line."""
    runs = ",\n".join(json.dumps(run, ensure_ascii=False, separators=(",", ":")) for run in found.get("runs", []))
    head = json.dumps({k: v for k, v in found.items() if k != "runs"}, indent=1)
    return f'{head[:-2]},\n "runs": [\n{runs}\n]}}\n' if runs else head + "\n"


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--repeat", type=int, default=5)
    parser.add_argument("--version", type=int, choices=list(VERSIONS), default=max(VERSIONS))
    parser.add_argument("--case", action="append", choices=[case.id for case in CASES if not case.aside])
    parser.add_argument("--aside", action="store_true", help="the cases that were kept aside, for a finished version only")
    parser.add_argument("--provider", choices=PROVIDERS, default=settings.AGENT_MODEL_PROVIDER)
    parser.add_argument("--model", help="default: AGENT_MODEL, or BEDROCK_MODEL with bedrock")
    parser.add_argument("--effort", default=settings.AGENT_REASONING_EFFORT, help="none: without thinking")
    parser.add_argument("--scripted", action="store_true", help="use the scripted stand-in: no network and no cost")
    parser.add_argument("--at-once", type=int, default=12)
    parser.add_argument("--save", type=Path)
    args = parser.parse_args()
    if args.case and args.aside:
        parser.error("Cases that were kept aside only run all together")
    model = ScriptedModel() if args.scripted else real_model(args.provider, args.model, args.effort)
    gate, cut_short = asyncio.Semaphore(args.at_once), []

    async def one(case):
        async with gate:
            for _ in range(5):
                run = await run_once(model, case, args.version)
                if not run["model_failed"]:
                    return kept(run)
                cut_short.append(run["cost_usd"])  # The provider was busy or down, which says nothing about the agent
                await asyncio.sleep(10)
            sys.exit(f"The provider keeps failing: {run['summary']}")

    chosen = [BY_ID[id] for id in args.case] if args.case else [case for case in CASES if case.aside == args.aside]
    runs = await asyncio.gather(*(one(case) for case in chosen for _ in range(args.repeat)))
    found = {"run_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "model": model.name, "version": args.version,
             "aside": args.aside, "cases": len(chosen), "cut_short": len(cut_short), "cost_cut_short_usd": round(sum(cut_short), 6), "totals": totals(runs)}
    print(json.dumps(found, indent=1))
    if not args.aside:
        found["runs"] = runs
        for case in chosen:
            mine = [r for r in runs if r["scenario"] == case.id]
            ends = sorted({f"{r['outcome'] or r['state']}{' (false)' if r['false_success'] else ''}" for r in mine})
            print(f"  {case.id:44} right {sum(r['right'] for r in mine)}/{len(mine)}  should be {case.ends}, was {', '.join(ends)}")
    if args.save:
        args.save.write_text(as_text(found), encoding="utf-8")


if __name__ == "__main__":
    asyncio.run(main())
