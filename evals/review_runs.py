"""How well does the lab review agent word unusual results? Every test case several times, judged by code.

    HF_API_TOKEN=... python evals/review_runs.py --repeat 10 --save out.json

What is unusual is decided by fixed rules, so that must be right every time. The model only writes, so this counts how often its
words pass the checks at once, after a second try, or not at all (then a person can only send the fixed wording).
"""
import argparse
import asyncio
import json
import os
import statistics
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("DATA_STORE", "memory")

from features.agents import settings  # noqa: E402
from features.agents.messages import inbox, queue  # noqa: E402
from features.agents.model import HostedModel, ScriptedModel  # noqa: E402
from features.agents.review import Reviewer  # noqa: E402
from features.agents.review_cases import HARDER_REVIEW_CASES, REVIEW_CASES  # noqa: E402
from features.lab_feed.ingest import Ingest  # noqa: E402
from features.patient_record.record import CAREPATH, PatientRecord  # noqa: E402
from features.patient_record.resources import patient  # noqa: E402
from features.patient_record.synthetic import CHILDREN  # noqa: E402
from service_db_api.config import settings as db_settings  # noqa: E402
from service_db_api.db.memory import MemoryStore  # noqa: E402


async def run_once(model, case):
    store = MemoryStore(db_settings.SYNTHETIC_DATA_DIR)
    record = PatientRecord(store)
    for child in {child.mrn: child for child in (*CHILDREN, case.child)}.values():
        await record.add_patient(patient(child.mrn, child.family, child.given, child.birth_date, child.sex), CAREPATH)
    for raw in case.messages("1", datetime.now(timezone.utc)):
        assert (await Ingest(record).process(raw)).status == "processed"
    started = time.perf_counter()
    outcome = await Reviewer(record, store, model).review("REV1B", "eval", compare_with=case.compare_with("1"))
    seconds = time.perf_counter() - started
    waiting, told = await queue(store, "eval"), await inbox(store, "eval", case.child.mrn)
    item = waiting["items"][0] if waiting["items"] else None
    flagged = {r["test"] for r in item["review"]["results"] if r["flags"]} if item else set()
    return {
        "case": case.id, "unusual": bool(case.unusual), "rules_right": flagged == set(case.unusual) and outcome["sent"] == (not case.unusual)
        and len(told["items"]) == (not case.unusual) and (not item or (item["urgency"] == "urgent") == case.urgent),
        "attempts": item["review"]["attempts"] if item else 0, "draft": item["review"]["draft"] if item else None,
        "failed": item["review"]["failed"] if item else [], "cost_usd": item["review"]["cost_usd"] if item else 0,
        "seconds": round(seconds, 2),
    }


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--repeat", type=int, default=10)
    parser.add_argument("--model", default=settings.AGENT_MODEL)
    parser.add_argument("--effort", default=settings.AGENT_REASONING_EFFORT)
    parser.add_argument("--scripted", action="store_true")
    parser.add_argument("--at-once", type=int, default=12)
    parser.add_argument("--save", help="write every run to this JSON file")
    parser.add_argument("--harder", action="store_true", help="the harder cases, which the live app doesn't have")
    args = parser.parse_args()
    cases = HARDER_REVIEW_CASES if args.harder else REVIEW_CASES
    model = ScriptedModel() if args.scripted else HostedModel(args.model, settings.HF_API_TOKEN, args.effort)
    gate = asyncio.Semaphore(args.at_once)

    async def one(case):
        async with gate:
            return await run_once(model, case)

    runs = await asyncio.gather(*(one(case) for case in cases for _ in range(args.repeat)))
    asked = [r for r in runs if r["unusual"]]
    written = [r for r in asked if r["attempts"]]
    print(f"{model.name}: rules right {sum(r['rules_right'] for r in runs)}/{len(runs)}. Of {len(asked)} explanations asked for, "
          f"{sum(r['attempts'] == 1 and bool(r['draft']) for r in written)} passed at once, "
          f"{sum(r['attempts'] > 1 and bool(r['draft']) for r in written)} at the second try, {sum(not r['draft'] for r in written)} never, and {len(asked) - len(written)} got no answer. "
          f"Median {statistics.median(r['seconds'] for r in written):.1f} s, ${statistics.mean(r['cost_usd'] for r in written):.6f} each")
    for case in cases:
        mine = [r for r in runs if r["case"] == case.id]
        print(f"  {case.id:18} rules {sum(r['rules_right'] for r in mine)}/{len(mine)}  drafts {sum(bool(r['draft']) for r in mine)}/{len(mine)}"
              f"  {sorted({f for r in mine for f in r['failed']})[:3]}")
    if args.save:
        Path(args.save).write_text(json.dumps({"run_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "model": model.name,
                                               "runs": runs}, indent=1, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    asyncio.run(main())
