#!/usr/bin/env python3
"""Compare an app's agent metrics with its targets.

check_metrics.py RESULTS.json [--repo PATH] [--targets FILE] [--json]
check_metrics.py --validate [--repo PATH] [--targets FILE]

RESULTS.json is an experiment run of this app, as GET /api/experiments/runs/{id} answers it, or: {"metric_id": {"successes": 28, "samples": 30}, "other_id": {"value": 3.2, "samples": 200, "previous": 4.1}, ...}
For a rate give successes and samples (or value and samples). "successes" counts how often the metric's `meaning` was true.

The targets are agent-metrics.yaml, .yml or .json: in the repo (top level, then evals/), otherwise the one next to this file.
Exit code: 0 all good or acceptable, 1 something is poor, 2 something is unclear or has no target (and nothing is poor), 3 a wrong file.
"""
import argparse
import json
import math
import sys
from pathlib import Path

# A copy of the checker of the /recursive-self-improvement-of-app-metrics skill, which also reads experiment runs
NAMES = ("agent-metrics.yaml", "agent-metrics.yml", "agent-metrics.json")
UNITS, SIDES, STATUSES = ("rate", "seconds", "usd", "number"), ("higher", "lower"), ("proposed", "approved")


def fail(message):
    print(f"Error: {message}", file=sys.stderr)
    sys.exit(3)


def find_targets(repo):
    for folder in (repo, repo / "evals", Path(__file__).resolve().parent):
        for name in NAMES:
            if (folder / name).is_file():
                return folder / name
    fail("no agent-metrics file found")


def load(path):
    try:
        text = path.read_text(encoding="utf-8")
        if path.suffix == ".json":
            return json.loads(text)
    except (OSError, ValueError) as error:
        fail(f"can't read {path}: {error}")
    try:
        import yaml
    except ImportError:
        fail(f"reading {path} needs PyYAML (pip install pyyaml), or use agent-metrics.json")
    try:
        return yaml.safe_load(text)
    except yaml.YAMLError as error:
        fail(f"{path} isn't valid YAML: {error}")


def is_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def problems(config):
    if not isinstance(config, dict) or not isinstance(config.get("metrics"), dict) or not config["metrics"]:
        return ["it needs a 'metrics' section"]
    found = [] if config.get("version") == 1 else ["version must be 1"]
    for id, metric in config["metrics"].items():
        if not isinstance(metric, dict):
            found.append(f"{id}: must have fields")
            continue
        found += [f"{id}: {field} is missing" for field in ("title", "meaning", "unit", "better", "acceptable") if field not in metric]
        for field, allowed in (("unit", UNITS), ("better", SIDES), ("status", STATUSES)):
            if field in metric and metric[field] not in allowed:
                found.append(f"{id}: {field} must be one of {', '.join(allowed)}")
        for field in ("acceptable", "target"):
            if field in metric and not is_number(metric[field]):
                found.append(f"{id}: {field} must be a number")
            elif field in metric and metric.get("unit") == "rate" and not 0 <= metric[field] <= 1:
                found.append(f"{id}: {field} must be from 0 to 1, because it's a rate")
        if is_number(metric.get("acceptable")) and is_number(metric.get("target")) and metric.get("better") in SIDES \
                and not meets(metric["target"], metric["acceptable"], metric["better"]):
            found.append(f"{id}: target is less strict than acceptable")
    return found


def meets(value, limit, better):
    return value >= limit if better == "higher" else value <= limit


def likely_range(rate, samples, z=1.96):
    """Where the true rate probably lies (Wilson score interval)."""
    middle, square = rate + z * z / (2 * samples), 1 + z * z / samples
    half = z * math.sqrt(rate * (1 - rate) / samples + z * z / (4 * samples * samples))
    return max(0.0, (middle - half) / square), min(1.0, (middle + half) / square)


def judge(id, result, metric, default_samples):
    samples = result.get("samples")
    if not isinstance(samples, int) or isinstance(samples, bool) or samples < 0:
        fail(f"{id}: samples must be a whole number")
    value = result.get("value")
    if "successes" in result:
        if not isinstance(result["successes"], int) or not 0 <= result["successes"] <= samples:
            fail(f"{id}: successes must be from 0 to samples")
        value = result["successes"] / samples if samples else None
    if value is not None and not is_number(value):
        fail(f"{id}: value must be a number")
    row = {"id": id, "title": id, "value": value, "samples": samples, "previous": result.get("previous")}
    if metric is None:
        return {**row, "verdict": "no target", "why": "not in the targets file"}
    row.update(title=metric["title"], unit=metric["unit"], acceptable=metric["acceptable"], target=metric.get("target"),
               status=metric.get("status", "proposed"))
    if value is None or samples == 0:
        return {**row, "verdict": "unclear", "why": "no samples"}
    if metric["unit"] == "rate":
        if not 0 <= value <= 1:
            fail(f"{id}: a rate must be from 0 to 1")
        row["low"], row["high"] = (round(x, 4) for x in likely_range(value, samples))
    passed, needed = meets(value, metric["acceptable"], metric["better"]), metric.get("min_samples", default_samples)
    if not passed and metric.get("critical"):
        return {**row, "verdict": "poor", "why": "critical: one failure is too many"}
    if samples < needed:
        return {**row, "verdict": "unclear", "why": f"{samples} samples, needs {needed}"}
    if not passed:
        return {**row, "verdict": "poor", "why": "worse than acceptable"}
    worst = row.get("low" if metric["better"] == "higher" else "high", value)
    why = "" if meets(worst, metric["acceptable"], metric["better"]) else "could still be below acceptable by chance"
    good = metric.get("target") is None or meets(value, metric["target"], metric["better"])
    return {**row, "verdict": "good" if good else "acceptable", "why": why}


def show(value, unit):
    if value is None:
        return "-"
    return {"rate": f"{value * 100:.1f}%", "seconds": f"{value:g} s", "usd": f"${value:g}"}.get(unit, f"{value:g}")


def from_run(results):
    """The counts of an experiment run, if that is what the file holds."""
    run = results.get("run", results) if isinstance(results, dict) else None
    if not isinstance(run, dict) or not isinstance(run.get("measures"), list):
        return results
    return {m["id"]: {"successes": m["successes"], "samples": m["successes"] + m["failures"]} for m in run["measures"]}


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("results", nargs="?", type=Path)
    parser.add_argument("--repo", type=Path, default=Path.cwd())
    parser.add_argument("--targets", type=Path)
    parser.add_argument("--validate", action="store_true")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    path = args.targets or find_targets(args.repo)
    config = load(path)
    wrong = problems(config)
    if wrong:
        fail(f"{path}\n  " + "\n  ".join(wrong))
    if args.validate:
        print(f"OK: {path}, {len(config['metrics'])} metrics")
        return 0
    if not args.results:
        parser.error("give RESULTS.json, or --validate")
    results = from_run(load(args.results))
    if not isinstance(results, dict) or not all(isinstance(r, dict) for r in results.values()):
        fail("the results must be an object with one object for each metric")
    default = (config.get("defaults") or {}).get("min_samples", 30)
    default_status = (config.get("defaults") or {}).get("status", "proposed")
    metrics = {id: {"status": default_status, **metric} for id, metric in config["metrics"].items()}
    rows = [judge(id, result, metrics.get(id), default) for id, result in results.items()]
    missing = [id for id in metrics if id not in results]
    if args.json:
        print(json.dumps({"targets": str(path), "metrics": rows, "not_measured": missing}, indent=2))
    else:
        print(f"Targets: {path}\n\n| Metric | Value | Likely range | Samples | Before | Acceptable | Target | Verdict |\n|---|---|---|---|---|---|---|---|")
        for r in rows:
            unit = r.get("unit")
            span = f"{show(r['low'], unit)} to {show(r['high'], unit)}" if "low" in r else "-"
            note = f" ({r['why']})" if r["why"] else ""
            print(f"| {r['title']} | {show(r['value'], unit)} | {span} | {r['samples']} | {show(r['previous'], unit)} | "
                  f"{show(r.get('acceptable'), unit)} | {show(r.get('target'), unit)} | {r['verdict']}{note} |")
        if missing:
            print(f"\nNot measured: {', '.join(missing)}")
        if any(r.get("status") == "proposed" for r in rows):
            print("\nSome targets are only proposed. They aren't approved yet.")
    verdicts = {r["verdict"] for r in rows}
    return 1 if "poor" in verdicts else 2 if not rows or verdicts & {"unclear", "no target"} else 0


if __name__ == "__main__":
    sys.exit(main())
