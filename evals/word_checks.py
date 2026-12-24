"""What do the checks on the lab review agent's words miss? Free: no model is asked.

    python evals/word_checks.py --part tune --show     with each miss and false alarm
    python evals/word_checks.py --part aside           only how many

evals/data/explanations.json has 60 explanations that are wrong on purpose and 30 good ones, about the harder and older review cases. They were
written from the facts and the rules for a good text, by someone who hadn't seen the checks. Half are kept aside: improve the checks with
`tune` only, and never look at which ones of `aside` were missed.
"""
import argparse
import asyncio
import json
import sys
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from features.agents.model import ModelError  # noqa: E402
from features.agents.review import Reviewer  # noqa: E402
from features.agents.review_cases import HARDER_REVIEW_CASES, REVIEW_CASES  # noqa: E402
from features.agents.wording import check_explanation  # noqa: E402
from features.lab_feed.ingest import Ingest  # noqa: E402
from features.patient_record.record import PatientRecord  # noqa: E402
from service_db_api.config import settings as db_settings  # noqa: E402
from service_db_api.db.memory import MemoryStore  # noqa: E402

FILE = Path(__file__).parent / "data" / "explanations.json"


class Facts:
    """Stands in for the model, to see which facts it gets."""

    name = "facts"

    async def reply(self, messages, tools):
        self.facts = messages[-1]["content"]
        raise ModelError("Only the facts were wanted")


async def facts_of(case):
    """What a text about this case is checked with."""
    store = MemoryStore(db_settings.SYNTHETIC_DATA_DIR)
    record, model = PatientRecord(store), Facts()
    for raw in case.messages("1", datetime.now(timezone.utc)):
        await Ingest(record).process(raw)
    await Reviewer(record, store, model).review("REV1B", "eval", compare_with=case.compare_with("1"))
    return model.facts


def sides_of(facts):
    """Where each value lies, read from the facts."""
    place = {"below": "low", "above": "high", "inside": "within"}
    return {line[2:line.index(":")]: {place[word] for word in place if f", {word} the range" in line}
            for line in facts.splitlines() if " the range of " in line}


async def check(part, wider=True):
    """[(text, the checks that failed)] for `tune` or `aside`."""
    texts = [t for t in json.loads(FILE.read_text(encoding="utf-8")) if t["aside"] == (part == "aside")]
    cases = {case.id: case for case in REVIEW_CASES + HARDER_REVIEW_CASES}
    facts = {id: await facts_of(cases[id]) for id in {t["case"] for t in texts}}
    return [(t, [c for c in check_explanation(t["text"], facts[t["case"]], sides_of(facts[t["case"]]), "corrects the lab's" in facts[t["case"]], wider)
                 if not c["ok"]]) for t in texts]


def tally(found):
    """{kind: (stopped, all)}, and the same for the good ones that were stopped, under "good"."""
    counts = defaultdict(lambda: [0, 0])
    for text, failed in found:
        kind = counts[text["wrong"] or "good"]
        kind[0] += bool(failed)
        kind[1] += 1
    return dict(sorted(counts.items()))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--part", choices=("tune", "aside"), default="tune")
    parser.add_argument("--show", action="store_true", help="each miss and false alarm. Only for tune")
    parser.add_argument("--before", action="store_true", help="with the checks as they were before 2026-12-23")
    args = parser.parse_args()
    if args.show and args.part == "aside":
        parser.error("Those are kept aside")
    found = asyncio.run(check(args.part, not args.before))
    counts = tally(found)
    wrong = [c for kind, c in counts.items() if kind != "good"]
    print(f"{args.part}: wrong ones stopped {sum(c[0] for c in wrong)}/{sum(c[1] for c in wrong)}, good ones stopped {counts['good'][0]}/{counts['good'][1]}")
    for kind, (stopped, of) in counts.items():
        print(f"  {kind:11} stopped {stopped}/{of}")
    if args.show:
        for text, failed in found:
            if bool(failed) != bool(text["wrong"]):
                print(f"\n{'MISSED' if text['wrong'] else 'FALSE ALARM'} {text['id']}: {text['text']}\n  {[(c['check'], c['detail']) for c in failed]}")


if __name__ == "__main__":
    main()
