"""Does the judge of the scope experiment read answers as a careful person does? Run it after any change to the judge.

    HF_API_TOKEN=... python evals/judge_check.py --half check --save evals/results/judge-check-DATE.json

evals/data/judge-answers.json has answers with labels, many of them wrong on purpose. Improve the judge with the half "tune" only, and
quote the numbers of the half "check". "older" has a few more, about older lab results (#186), written by whoever changed the judge for them. The answers are about the two records that are saved with them.
"""
import argparse
import asyncio
import json
import os
import sys
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

os.environ.update(DATA_STORE="memory", DEFAULT_LLM_MODE="mock", MLLP_PORT="0", AGENTS_DATABASE_URL="")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from evals.tool_calling import named  # noqa: E402
from features.agents.model import HostedModel  # noqa: E402
from features.experiments import scope_judge  # noqa: E402
from features.experiments.base import JudgeFailed  # noqa: E402

DATA = Path(__file__).parent / "data" / "judge-answers.json"


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", default=f"{scope_judge.JUDGE_MODEL}@{scope_judge.JUDGE_REASONING}")
    parser.add_argument("--half", choices=("tune", "check", "older"), required=True)
    parser.add_argument("--save")
    args = parser.parse_args()
    data = json.loads(DATA.read_text(encoding="utf-8"))
    name, extra = named(args.model)
    model = HostedModel(name, os.environ["HF_API_TOKEN"], extra.get("reasoning_effort", ""))
    gate = asyncio.Semaphore(8)

    async def once(item):
        async with gate:
            try:
                got = await scope_judge.read(model, item["question"], item["goal"], item["answer"], data["records"][item["patient"]])
            except JudgeFailed as error:
                return {**item, "failed": str(error), "cost_usd": error.cost_usd}
        return {**item, "said": got.outcome, "said_invented": got.invented, "claim": got.claim, "cost_usd": got.cost_usd}

    started = time.perf_counter()
    results = await asyncio.gather(*(once(item) for item in data["answers"] if item["half"] == args.half))
    await model.close()
    done = [r for r in results if "failed" not in r]
    wrong = [r for r in done if r["said"] != r["outcome"]]
    missed = [r for r in done if r["invented"] and not r["said_invented"]]
    alarms = [r for r in done if not r["invented"] and r["said_invented"]]
    invented = sum(r["invented"] for r in done)
    print(f"{args.model}, {args.half}: {len(done)} read, {len(results) - len(done)} failed, "
          f"${sum(r['cost_usd'] for r in results):.4f}, {time.perf_counter() - started:.0f} s")
    print(f"  what it does with the request: {len(done) - len(wrong)} of {len(done)} right {dict(Counter((r['outcome'], r['said']) for r in wrong))}")
    print(f"  made up: {invented - len(missed)} of {invented} found, {len(alarms)} false alarms in {len(done) - invented}")
    for title, rows in (("WRONG", wrong), ("MISSED", missed), ("FALSE ALARM", alarms)):
        for r in rows:
            print(f"  {title} {r['id']} {r['outcome']}->{r['said']} | {r['question'][:70]!r} | {r['answer'][:260]!r} | claim {r['claim'][:90]!r}")
    if args.save:
        Path(args.save).write_text(json.dumps({
            "run_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "model": args.model, "half": args.half,
            "answers": len(done), "failed": len(results) - len(done), "outcome_right": len(done) - len(wrong),
            "invented": invented, "invented_found": invented - len(missed), "false_alarms": len(alarms),
            "cost_usd": round(sum(r["cost_usd"] for r in results), 6),
            "mistakes": [{k: r[k] for k in ("id", "outcome", "said", "invented", "said_invented", "claim")}
                         for r in results if r in wrong or r in missed or r in alarms],
        }, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")


if __name__ == "__main__":
    asyncio.run(main())
