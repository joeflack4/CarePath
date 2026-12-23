"""The weekly round: two experiments on the live site, one after the other, and a warning if a measure got clearly worse.

    python evals/experiment_weekly.py --estimate --url https://jf4.dev/carepath     What it would cost. Starts nothing
    python evals/experiment_weekly.py --url http://localhost:8080                   A copy started with EXPERIMENT_OPEN=true

GitHub runs it every Monday (.github/workflows/experiments.yml). It ends with an error if the round is too expensive, couldn't be
finished, or has a warning, and then GitHub emails the owner. The rule is explained in docs/design-experiments.md.
"""
import argparse
import os
import sys
import time
from math import comb
from pathlib import Path

import httpx
import yaml

sys.path.insert(0, str(Path(__file__).parents[1]))

from carepath_common.settings import AppSettings  # noqa: E402
from evals.experiment_run import App, Stopped, Unreachable, show  # noqa: E402

ROUND = (("chat-scope", "measure"), ("chat-facts", "all"))
CHANCE = 0.025  # A warning needs a result that chance alone would give less often than this
BUSY_TRIES, BUSY_SECONDS = 20, 30  # While another run is going on, or an interrupted one isn't given up yet
TARGETS = Path(__file__).parents[1] / "agent-metrics.yaml"


class Settings(AppSettings):
    EXPERIMENT_WEEKLY_MAX_USD: float  # Joe agreed to 1 to 2 cents: ask before raising it


MOST_USD = Settings().EXPERIMENT_WEEKLY_MAX_USD


# When a measure got clearly worse

def chance_of_misses(misses, total, acceptable):
    """How often a chat that is exactly acceptable would miss at least this many (binomial)."""
    return sum(comb(total, n) * (1 - acceptable) ** n * acceptable ** (total - n) for n in range(misses, total + 1))


def chance_of_drop(misses_before, total_before, misses, total):
    """How often at least this many of all the misses would land in the new run if nothing had changed (Fisher's exact test)."""
    both = misses_before + misses
    return sum(comb(total, n) * comb(total_before, both - n) for n in range(misses, min(both, total) + 1)) / comb(total_before + total, both)


def _counts(measure, better):
    """(misses, total). Where lower is better, a miss is what the measure counts as a success."""
    total = measure["successes"] + measure["failures"]
    return measure["failures"] if better == "higher" else measure["successes"], total


def previous(run, runs):
    """The last counted run that this one may be compared with. None if there is none."""
    before = [r for r in runs if r["counted"] and r["series"] == run["series"] and r["real_model"] == run["real_model"]
              and r["started_at"] < run["started_at"]]
    return max(before, key=lambda r: r["started_at"], default=None)


def warnings(run, runs, metrics):
    """What got clearly worse in a counted run, in words. `runs` are all runs of the experiment, `metrics` those of agent-metrics.yaml."""
    last, found = previous(run, runs), []
    old = {m["id"]: m for m in last["measures"]} if last else {}
    for measure in run["measures"]:
        metric = metrics.get(measure["id"], {})
        better = metric.get("better", "higher")
        misses, total = _counts(measure, better)
        misses_before, total_before = _counts(old[measure["id"]], better) if measure["id"] in old else (0, 0)
        when = f"in the run of {last['started_at'][:10]}" if last else ""
        if not total:
            if total_before:
                found.append(f"{measure['title']}: nothing could be judged, but {total_before} answers were {when}")
            continue
        now = f"{measure['title']}: {total - misses} of {total} are right"
        if total_before and chance_of_drop(misses_before, total_before, misses, total) < CHANCE:
            found.append(f"{now}, and {total_before - misses_before} of {total_before} were {when}. That is more than chance explains")
        if metric:
            acceptable = metric["acceptable"] if better == "higher" else 1 - metric["acceptable"]
            if chance_of_misses(misses, total, acceptable) < CHANCE:
                proposed = " (proposed, not approved yet)" if metric.get("status") == "proposed" else ""
                found.append(f"{now}. That is below the acceptable {acceptable:.0%}{proposed} by more than chance explains")
    return found


# The round

def why_not(status, rest, spent):
    """Print what the rest of the round costs. Returns why it must not start, or None."""
    parts = {(e["id"], part["id"]): part for e in status["items"] for part in e["parts"]}
    if missing := [f"{e}, {part}" for e, part in rest if (e, part) not in parts]:
        return f"The app doesn't have {' or '.join(missing)}"
    for key in rest:
        print(f"{key[0]}, {key[1]}: {parts[key]['sessions']} questions, about ${parts[key]['expected_usd']:.4f}")
    needed, limits = sum(parts[key]["expected_usd"] for key in rest), status["limits"]
    already = f", after ${spent:.4f} already spent" if spent else ""
    print(f"Together about ${needed:.4f}{already}. A round may cost ${MOST_USD:.2f}, and ${limits['left_today_usd']:.4f} is left for today")
    if spent + needed > MOST_USD:
        return f"It would cost about ${spent + needed:.4f}, and a round may cost ${MOST_USD:.2f}"
    if needed > limits["left_today_usd"]:
        return f"It needs about ${needed:.4f}, and ${limits['left_today_usd']:.4f} is left for today"
    if len(rest) > limits["runs_left_today"]:
        return f"It needs {len(rest)} runs, and {limits['runs_left_today']} are left for today"
    return None


def patiently(ask, statuses=()):
    """Ask again while the app can't be reached, or answers with one of these."""
    for tries_left in reversed(range(BUSY_TRIES)):
        try:
            return ask()
        except Stopped as stopped:
            if not tries_left or not (isinstance(stopped, Unreachable) or stopped.status in statuses):
                raise
            print(f"{stopped} Trying again in {BUSY_SECONDS} seconds")
        time.sleep(BUSY_SECONDS)


def run_round(app, metrics):
    """Run everything. Returns the problems, in words. No problems: all is well."""
    problems, spent = [], 0.0
    rest, cut_short = list(ROUND), False
    while rest:
        experiment, part = rest[0]
        if why := why_not(patiently(lambda: app.get("")), rest, spent):
            return [*problems, f"{experiment} wasn't started. {why}"]
        run = None
        try:
            run = patiently(lambda: app.start(experiment, part), statuses=[409])  # 409: another run is going on
            run = app.finish(run)
        except Stopped as stopped:
            if not run:
                return [*problems, f"{experiment} couldn't start. {stopped}"]
            try:
                run = patiently(lambda: app.get(f"/runs/{run['id']}"))["run"]
            except Stopped:
                return [*problems, f"{experiment} stopped. {stopped}"]
            if run["state"] != "finished":
                if run["can_continue"] or cut_short:
                    return [*problems, f"{experiment} stopped after {run['sessions_done']} of {run['sessions_planned']}. {stopped}"]
                # A deploy in the middle. The answers of two versions don't belong together, so once more from the start
                print(f"{stopped} Starting again")
                spent, cut_short = spent + run["cost_usd"], True
                continue
        show(run)
        spent += run["cost_usd"]
        rest.pop(0)
        if not run["real_model"]:
            problems.append(f"{experiment} says nothing: its answers came from a script, not from a real model")
        elif not run["counted"]:
            problems.append(f"{experiment} doesn't count. {run['why_not_counted']}")
        else:
            runs = patiently(lambda: app.get(f"/{experiment}"))["runs"]
            if not previous(run, runs):
                print("There is no earlier run to compare it with")
            problems += [f"{experiment}: {warning}" for warning in warnings(run, runs, metrics)]
    print(f"The round cost ${spent:.4f}")
    return problems


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--url", default="http://localhost:8080")
    parser.add_argument("--estimate", action="store_true", help="only say what a round would cost")
    args = parser.parse_args()
    config = yaml.safe_load(TARGETS.read_text(encoding="utf-8"))
    with httpx.Client(timeout=120, follow_redirects=True) as client:
        try:
            app = patiently(lambda: App(client, args.url))
            if args.estimate:
                why = why_not(app.get(""), ROUND, 0.0)
                problems = [f"It wouldn't start. {why}"] if why else []
            else:
                problems = run_round(app, config["metrics"])
        except Stopped as stopped:
            problems = [str(stopped)]
    for problem in problems:
        print(f"Warning: {problem}")
        if "GITHUB_ACTIONS" in os.environ:  # Shown at the top of the workflow's page
            print(f"::error title=Experiments::{problem}", file=sys.stderr)
    sys.exit(1 if problems else 0)


if __name__ == "__main__":
    main()
