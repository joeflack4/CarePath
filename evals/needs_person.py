"""Does this need a person? Fixed rules, Jev and a language model, on code matches and on new lab results.

    TYPESAFE_API_KEY=... HF_API_TOKEN=... python evals/needs_person.py --part test --save features/agents/recorded/second-opinion.json

The items were written and labelled by someone who hadn't seen the rules. Half of them ("tune") were for choosing Jev's limits, the other
half ("test") only for judging. What counts:
  missed    nothing would have pointed out what needed a person. The mistake that matters
  needless  it would have pointed at something that is fine
A person approves every code match anyway. There, a miss means that they get no warning.
"app" are the code matches in the app's own test cases that pass the fixed rules. They came after the limits were set.
"healthy" are made here: ordinary results of children whose values wander around their own level by up to a tenth of the range's width.
"feed" are ordinary results after the app's own sample histories, which jump about more than real ones.
"rules + jev" is how the app would use it: Jev may add a person, and never takes one away.
"""
import argparse
import asyncio
import json
import os
import random
import statistics
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from features.agents import settings  # noqa: E402
from features.agents.desk import fits  # noqa: E402
from features.agents.model import HostedModel, ModelError  # noqa: E402
from features.agents.review import big_change, place_of  # noqa: E402
from features.agents.second_opinion import SAME_TEST, TELL_FAMILY, Jev, NoOpinion, match_facts, result_facts  # noqa: E402
from features.agents.scenarios import SCENARIOS  # noqa: E402
from features.lab_feed.catalog import BMP, BY_LOINC, CBC, TESTS  # noqa: E402
from features.lab_feed.ingest import Ingest  # noqa: E402
from features.lab_feed.synthetic import generate_feed  # noqa: E402
from features.patient_record.record import PatientRecord  # noqa: E402
from features.patient_record.synthetic import CHILDREN  # noqa: E402
from service_db_api.config import settings as db_settings  # noqa: E402
from service_db_api.db.memory import MemoryStore  # noqa: E402

KINDS = ("matches", "results", "app", "healthy", "feed")
MATCHES = ("matches", "app")
DATA = Path(__file__).parent / "data"
BY_NAME = {test.name.split(" [")[0]: test for test in TESTS}


def own_matches():
    """Each match that the app's own cases may propose and the fixed rules find nothing wrong with, once."""
    found = {}
    for scenario in SCENARIOS:
        for standard, (code, name) in scenario.own_codes.items():
            test = BY_LOINC[standard]
            if all(fits(name, test.unit, test)) and not scenario.change:
                found[code, standard] = {"lab_code": code, "lab_name": name, "lab_unit": test.unit, "standard_name": test.name.split(" [")[0],
                                         "standard_unit": test.unit, "same": code in scenario.right_matches}
    return list(found.values())


def ordinary(rng, test, spread, days):
    """A healthy child's results for one test, newest first."""
    width = test.high - test.low
    level = test.low + width * rng.uniform(0.3, 0.7)
    values = [round(level + width * rng.gauss(0, spread), 1) for _ in range(5)]
    return {"test": test.name.split(" [")[0], "value": values[0], "unit": test.unit, "low": test.low, "high": test.high,
            "previous": [{"value": v, "days_ago": days * (n + 1)} for n, v in enumerate(values[1:])]}


def healthy(count=100):
    """Only those that the rules call routine, with no earlier value outside its range."""
    rng, items = random.Random(20261222), []
    while len(items) < count:
        panel, spread, days = rng.choice((CBC, BMP)), rng.uniform(0.02, 0.1), rng.choice((1, 7, 30, 90))
        tests = [test for test in TESTS if test.panel == panel]
        item = {"age_years": rng.randint(1, 17), "needs_person": False,
                "results": [ordinary(rng, test, spread, days) for test in rng.sample(tests, rng.choice((1, 2, len(tests))))]}
        calm = all(r["low"] <= v <= r["high"] for r in item["results"] for v in (r["value"], *(p["value"] for p in r["previous"])))
        if calm and not by_rules("healthy", item):
            items.append(item)
    return items


async def after_the_feed(count=100):
    """New results inside their ranges, for the app's children with their sample histories. Only those that the rules call routine."""
    rng, now, store = random.Random(20261222), datetime(2026, 12, 22, 12, tzinfo=timezone.utc), MemoryStore(db_settings.SYNTHETIC_DATA_DIR)
    record, items = PatientRecord(store), []
    for message in generate_feed(now):
        await Ingest(record).process(message)
    history = {child.mrn: await record.observations(child.mrn, "laboratory") for child in CHILDREN}
    while len(items) < count:
        child, panel = rng.choice(CHILDREN), rng.choice((CBC, BMP))
        results = []
        for test in (test for test in TESTS if test.panel == panel):
            before = [r["resource"] for r in reversed(history[child.mrn]) if r["resource"]["code"]["coding"][0]["code"] == test.loinc
                      and "valueQuantity" in r["resource"]]
            results.append({
                "test": test.name.split(" [")[0], "value": round(rng.uniform(test.low, test.high), 1), "unit": test.unit, "low": test.low,
                "high": test.high, "previous": [{"value": r["valueQuantity"]["value"],
                                                 "days_ago": (now - datetime.fromisoformat(r["effectiveDateTime"])).total_seconds() / 86400} for r in before]})
        item = {"age_years": now.year - int(child.birth_date[:4]), "needs_person": False, "results": results}
        if not by_rules("feed", item):
            items.append(item)
    return items


async def load(kind, part):
    if kind in ("healthy", "feed"):
        return [{**item, "number": n} for n, item in enumerate(healthy() if kind == "healthy" else await after_the_feed())]
    if kind == "app":
        return [{**item, "number": n} for n, item in enumerate(own_matches())]
    items = json.loads((DATA / f"needs-person-{kind}.json").read_text(encoding="utf-8"))
    return [{**item, "number": n} for n, item in enumerate(items) if part in ("all", item["part"])]


def wanted(kind, item):
    return not item["same"] if kind in MATCHES else item["needs_person"]


def facts(kind, item):
    if kind in MATCHES:
        return match_facts(item["lab_code"], item["lab_name"], item["lab_unit"], item["standard_name"], item["standard_unit"])
    return result_facts(item["results"], item["age_years"])


def by_rules(kind, item):
    if kind in MATCHES:
        return not all(fits(item["lab_name"], item["lab_unit"], BY_NAME[item["standard_name"]]))
    return any(place_of(r["value"], r["low"], r["high"])[1]
               or big_change(r["value"], r["low"], r["high"], r["previous"][0]["value"] if r["previous"] else None)
               for r in item["results"])


async def by_language_model(model, kind, item):
    question, words = (SAME_TEST, ("yes", "no")) if kind in MATCHES else (TELL_FAMILY, ("no", "yes"))
    reply = await model.reply([{"role": "system", "content": f"{question}\nAnswer with one word: yes or no."},
                               {"role": "user", "content": json.dumps(facts(kind, item), ensure_ascii=False)}], [])
    word = reply.text.strip().lower().strip(".")
    if word not in words:
        raise ModelError("It didn't answer yes or no")
    return word == words[1], reply.cost_usd


def report(name, kind, runs):
    needed, fine = [r for r in runs if r["want"]], [r for r in runs if not r["want"]]
    missed, needless = sum(not r["got"] for r in needed), sum(r["got"] for r in fine)
    print(f"  {name:16} right {sum(r['got'] == r['want'] for r in runs)}/{len(runs)}, missed {missed}/{len(needed)}, "
          f"needless {needless}/{len(fine)}" + (f", median {statistics.median(r['seconds'] for r in runs):.2f} s, "
                                                f"${1000 * statistics.mean(r['cost_usd'] for r in runs):.4f} for 1,000, failed "
                                                f"{sum(r['failed'] for r in runs)}" if name in ("jev", "language model") else ""))


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--part", choices=("tune", "test", "all"), default="test")
    parser.add_argument("--limits", action="store_true", help="show what each limit for Jev would do. Only with --part tune")
    parser.add_argument("--mistakes", action="store_true")
    parser.add_argument("--kind", action="append", choices=KINDS, help="only this one. The others stay as they are in the saved file")
    parser.add_argument("--save", type=Path)
    args = parser.parse_args()
    if args.limits and args.part != "tune":
        parser.error("Choose limits on the tune part only")
    jev, gate, saved = Jev(os.environ["TYPESAFE_API_KEY"]), asyncio.Semaphore(12), []
    model = HostedModel(settings.AGENT_MODEL, settings.HF_API_TOKEN, settings.AGENT_REASONING_EFFORT)
    for kind in args.kind or KINDS:
        items = await load(kind, args.part)

        async def once(way, item):
            async with gate:
                started, row = time.perf_counter(), {"kind": kind, "item": item["number"], "way": way, "want": wanted(kind, item),
                                                     "sure": None, "cost_usd": 0.0, "failed": False}
                try:
                    if way == "rules":
                        got = by_rules(kind, item)
                    elif way == "jev":
                        opinion = await (jev.match if kind in MATCHES else jev.result)(facts(kind, item))
                        got, row["sure"], row["cost_usd"] = opinion.needs_person, opinion.sure, opinion.cost_usd
                    else:
                        got, row["cost_usd"] = await by_language_model(model, kind, item)
                except (NoOpinion, ModelError):  # As in the app: without an opinion, only the rules count
                    got, row["failed"] = by_rules(kind, item), True
                return {**row, "got": got, "seconds": round(time.perf_counter() - started, 3)}

        ways = {way: await asyncio.gather(*(once(way, item) for item in items)) for way in ("rules", "jev", "language model")}
        both = [{**r, "way": "rules + jev", "got": r["got"] or j["got"]} for r, j in zip(ways["rules"], ways["jev"])]
        print(f"\n{kind}, {args.part}: {len(items)} items")
        for way, runs in [*ways.items(), ("rules + jev", both)]:
            report(way, kind, runs)
            saved += runs
        if args.limits:
            for limit in (0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9):
                report(f"jev from {limit}", kind, [{**r, "got": r["sure"] >= limit} for r in ways["jev"] if r["sure"] is not None])
        if args.mistakes:
            by_number = {item["number"]: item for item in items}
            for r in ways["jev"]:
                if r["got"] != r["want"]:
                    print("   ", "missed" if r["want"] else "needless", r["sure"], json.dumps(by_number[r["item"]], ensure_ascii=False)[:330])
    await jev.close()
    await model.close()
    if args.save:
        if args.kind and args.save.exists():
            saved = [r for r in json.loads(args.save.read_text(encoding="utf-8"))["runs"] if r["kind"] not in args.kind] + saved
        lines = ",\n".join(json.dumps(r) for r in saved)
        args.save.write_text(f'{{"run_at": "{datetime.now(timezone.utc).isoformat(timespec="seconds")}", "part": "{args.part}", '
                             f'"runs": [\n{lines}\n]}}\n', encoding="utf-8")


if __name__ == "__main__":
    asyncio.run(main())
