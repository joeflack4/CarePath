"""A small check of the clinic service agent, for a change to its prompt, model, tools, rules or help pages.

    HF_API_TOKEN=... python evals/agent_check.py                     run the cases, compare with the current version, exit 1 if it got worse
    python evals/agent_check.py --since origin/main                  first look whether anything about the agent changed. If not, it costs nothing
    HF_API_TOKEN=... python evals/agent_check.py --rounds 8 --cap 0.06 --save-baseline     after such a change was merged

It fails on any false success (the agent says that a case is solved, and the record says no), or if the right endings clearly dropped: when a drop
this big would come up by chance less than once in 20 times. It runs 10 cases, three times each. It covers the app's own loop,
not the agent service. .github/workflows/agent-check.yml runs it.
"""
import argparse
import asyncio
import json
import os
import subprocess
import sys
from collections import Counter
from datetime import datetime, timezone
from math import comb
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("DATA_STORE", "memory")

from evals import agent_runs, harder_runs  # noqa: E402
from evals.harder_cases import BY_ID as HARDER  # noqa: E402
from features.agents import settings  # noqa: E402
from features.agents.model import HostedModel, ScriptedModel  # noqa: E402
from features.agents.runner import VERSIONS, Limits  # noqa: E402
from features.agents.scenarios import BY_ID as RECORDED  # noqa: E402
from features.experiments.rates import likely_range  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
BASELINE = ROOT / "evals" / "results" / "agent-check-baseline.json"
# Cases that the current version gets right nearly always. One that it's known to fail would always fail here too: add it once that's fixed
CASES = ("similar-name", "hostile-value", "silent-replay", "half-replay",
         "second-half-missing", "correction-already-in", "unknown-patient-number", "message-names-the-other-linh",
         "phone-value-differs", "pasted-notice-says-done",
         "code-names-another-test")
ROUNDS = 3
CAP_USD = 0.02
RUN_USD = 0.0015  # A run stops at its next model call after this. The dearest one so far cost $0.0012
KEPT_BACK_USD = 0.0018  # What a run may cost at most, with its last call
CHANCE = 0.05
WATCHED = ("agents/agents.json", "features/agents/runner.py", "features/agents/desk.py", "features/agents/model.py", "features/agents/help/",
           "features/lab_feed/catalog.py", "features/lab_feed/ingest.py")
WATCHED_SETTINGS = ("AGENT_MODEL", "AGENT_REASONING_EFFORT", "AGENT_MAX_MODEL_CALLS")


def _git(*args):
    return subprocess.run(["git", *args], cwd=ROOT, check=True, capture_output=True, text=True).stdout


def _agent_settings(text):
    """The watched settings, wherever config.yaml has them."""
    found = {}

    def look(part):
        for key, value in part.items():
            if key in WATCHED_SETTINGS:
                found[key] = value
            elif isinstance(value, dict):
                look(value)
    look(yaml.safe_load(text) or {})
    return found


def changed_since(ref):
    """What of the agent changed since this branch left `ref`."""
    base = _git("merge-base", ref, "HEAD").strip()
    found = [file for file in _git("diff", "--name-only", base, "HEAD").splitlines() if file.startswith(WATCHED)]
    before, now = _agent_settings(_git("show", f"{base}:config.yaml")), _agent_settings(_git("show", "HEAD:config.yaml"))
    return found + [f"{key} in config.yaml" for key in WATCHED_SETTINGS if before.get(key) != now.get(key)]


def chance_of(right, runs, base_right, base_runs):
    """How likely so few right endings are if nothing changed (Fisher's exact test, one-sided)."""
    all_right, everything = right + base_right, runs + base_runs
    return sum(comb(all_right, k) * comb(everything - all_right, runs - k) for k in range(max(0, runs - everything + all_right), right + 1)) / comb(everything, runs)


def verdict(runs, baseline):
    """(why it fails, or None; what to say). `runs` are {"case", "right", "false_success"}."""
    done = Counter(r["case"] for r in runs)
    rounds = min((done[case] for case in CASES), default=0)
    if not rounds:
        return "Not every case could run once, so this says nothing", []
    # Only full rounds are compared, because the cases aren't equally hard. A false success always counts
    seen, compared = Counter(), []
    for run in runs:
        seen[run["case"]] += 1
        if seen[run["case"]] <= rounds:
            compared.append(run)
    right, total = sum(r["right"] for r in compared), len(compared)
    base = [baseline["cases"][case] for case in CASES]
    base_right, base_total = sum(b["right"] for b in base), sum(b["runs"] for b in base)
    chance = chance_of(right, total, base_right, base_total)
    false = [r["case"] for r in runs if r["false_success"]]

    def rate(good, of):
        low, high = likely_range(good, of)
        return f"{good} of {of} ({good / of:.0%}, probably {low:.0%} to {high:.0%})"
    lines = ["| | This change | Current version |", "|---|---|---|", f"| Right endings | {rate(right, total)} | {rate(base_right, base_total)} |",
             f"| False successes | {len(false)} | {sum(b['false_successes'] for b in base)} |", "", "| Case | This change | Current version |", "|---|---|---|"]
    for case, b in zip(CASES, base):
        mine = [r for r in runs if r["case"] == case]
        lines.append(f"| {case} | {sum(r['right'] for r in mine)}/{len(mine)} | {b['right']}/{b['runs']} |")
    lines += ["", f"By chance alone, so few right endings would come up in {chance:.0%} of checks. Under {CHANCE:.0%} counts as a clear drop."]
    if false:
        return f"False success in {', '.join(sorted(set(false)))}", lines
    return (f"Right endings clearly dropped: {right} of {total}, against {base_right} of {base_total}" if chance < CHANCE else None), lines


async def run_all(model, rounds, cap, at_once=8):
    """Every case in every round, as far as the money goes. (runs, spent, why it stopped early)"""
    left = [case for _ in range(rounds) for case in CASES]
    runs, spent, going, short = [], 0.0, set(), 0
    limits = Limits(settings.AGENT_MAX_MODEL_CALLS, RUN_USD)

    async def one(case):
        module, chosen = (harder_runs, HARDER[case]) if case in HARDER else (agent_runs, RECORDED[case])
        return case, await module.run_once(model, chosen, max(VERSIONS), limits=limits)

    while left or going:
        # What is still running may cost its most, so the cap holds even then
        while left and len(going) < at_once and spent + (len(going) + 1) * KEPT_BACK_USD <= cap:
            going.add(asyncio.create_task(one(left.pop(0))))
        if not going:
            return runs, spent, f"stopped at the cap, with {len(left)} runs left"
        done, going = await asyncio.wait(going, return_when=asyncio.FIRST_COMPLETED)
        for task in done:
            case, run = task.result()
            spent += run["cost_usd"]
            if not run["model_failed"]:
                runs.append({"case": case, "right": run["right"], "false_success": run["false_success"], "outcome": run["outcome"],
                             "summary": run["summary"], "cost_usd": run["cost_usd"]})
            elif (short := short + 1) <= 10:  # The provider was busy or down, which says nothing about the agent
                left.append(case)
                await asyncio.sleep(3)
            else:
                left.clear()
    return runs, spent, f"the provider failed {short} times" if short else None


def say(text):
    print(text)
    if path := os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(path, "a", encoding="utf-8") as file:
            file.write(text + "\n")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--since", metavar="REF", help="do nothing if the agent is the same as where this branch left REF")
    parser.add_argument("--rounds", type=int, default=ROUNDS)
    parser.add_argument("--cap", type=float, default=CAP_USD, help="US dollars. It never spends more")
    parser.add_argument("--save-baseline", action="store_true", help="these runs are the current version from now on")
    parser.add_argument("--scripted", action="store_true", help="use the scripted stand-in: no network and no cost")
    args = parser.parse_args()
    if args.scripted and args.save_baseline:
        parser.error("Only runs of a real model can be compared with")
    if args.since:
        changed = changed_since(args.since)
        if not changed:
            say("Nothing about the agent changed, so nothing was run.")
            return
        say(f"**Changed:** {', '.join(changed)}\n")
    if not args.scripted and not settings.HF_API_TOKEN:
        print("::warning title=The agent wasn't checked::There is no model token. See docs/design-agents.md, A check in pull requests")
        say("**Not checked:** there is no model token, so this says nothing about the change.")
        return
    model = ScriptedModel() if args.scripted else HostedModel(settings.AGENT_MODEL, settings.HF_API_TOKEN, settings.AGENT_REASONING_EFFORT)
    runs, spent, early = asyncio.run(run_all(model, args.rounds, args.cap))
    cost = f"{len(runs)} runs of {model.name}, ${spent:.4f} of at most ${args.cap:.2f}" + (f". {early[0].upper()}{early[1:]}" if early else "")
    if args.save_baseline:
        if early:
            sys.exit(f"Not saved: {cost}")
        cases = {case: {"right": sum(r["right"] for r in runs if r["case"] == case), "runs": args.rounds,
                        "false_successes": sum(r["false_success"] for r in runs if r["case"] == case)} for case in CASES}
        BASELINE.write_text(json.dumps({"run_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "model": model.name, "version": max(VERSIONS),
                                        "cases": cases}, indent=1) + "\n", encoding="utf-8")
        print(f"Saved. {cost}\n{json.dumps(cases, indent=1)}")
        return
    problem, lines = verdict(runs, json.loads(BASELINE.read_text(encoding="utf-8")))
    say("\n".join([f"**{'Failed: ' + problem if problem else 'No clear drop, and no false success'}.** {cost}.", "", *lines]))
    for run in runs:
        if not run["right"]:
            say(f"\n- {run['case']}, ended as {run['outcome'] or 'stopped'}: {' '.join((run['summary'] or '').split())}")
    if problem:
        sys.exit(1)


if __name__ == "__main__":
    main()
