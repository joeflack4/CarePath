"""Totals over the recorded runs. Everything the console shows comes from runs that really happened."""
import json
import statistics
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional

from features.agents.runner import SUCCESS, VERSIONS
from features.agents.scenarios import SCENARIOS

FILE = Path(__file__).parent / "recorded" / "runs.json"
HIDDEN = {"visitor", "messages", "queue", "raw", "matches", "nudges", "fault", "order", "waiting_for", "updated_at", "_id",
          "approvals_refused", "model_failed", "blocked", "said_no", "run_id", "undone"}
DETAILS = {"steps", "request", "expected", "mrn", "patient_name", "summary", "pending", "confirmation", "notes_to_lab"}


def public(case: Dict[str, Any], details: bool = True) -> Dict[str, Any]:
    """A case as the page gets it: without the visitor and the raw conversation."""
    return {k: v for k, v in case.items() if k not in HIDDEN and (details or k not in DETAILS)}


@lru_cache(maxsize=1)
def recorded() -> Dict[str, Any]:
    """{"recorded_at", "cut_short", "runs"}. The file is made by evals/agent_runs.py."""
    if not FILE.exists():
        return {"recorded_at": None, "cut_short": {"runs": 0, "cost_usd": 0}, "runs": []}
    return json.loads(FILE.read_text(encoding="utf-8"))


def find_run(id: str) -> Optional[Dict[str, Any]]:
    return next((run for run in recorded()["runs"] if run["id"] == id), None)


def totals(number: int, runs: List[Dict[str, Any]], recorded_at: str) -> Dict[str, Any]:
    confirmed = sum(r["outcome"] in SUCCESS and r["confirmed"] for r in runs)
    cost = sum(r["cost_usd"] for r in runs)
    return {
        "version": number, "label": VERSIONS[number].label, "changes": list(VERSIONS[number].changes),
        "model": runs[0]["model"], "recorded_at": recorded_at, "runs": len(runs),
        "said_fixed": sum(r["said"] in SUCCESS for r in runs),
        "confirmed_fixed": confirmed,
        "false_successes": sum(r["false_success"] for r in runs),
        "refused_claims": sum(r["refused_claims"] for r in runs),
        "right": sum(r["right"] for r in runs),
        "approvals": sum(r["approvals"] for r in runs),
        "approvals_refused": sum(r["approvals_refused"] for r in runs),
        "cost_usd": round(cost, 6),
        "cost_per_confirmed_usd": round(cost / confirmed, 6) if confirmed else None,
        "median_seconds": round(statistics.median(r["seconds"] for r in runs), 1),
    }


def live(cases: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """How visitors' cases ended, for each version of the agent and each model, newest first. A case that the model's provider cut short says nothing about it."""
    groups: Dict[tuple, List[Dict[str, Any]]] = {}
    for case in sorted(cases, key=lambda c: c["started_at"], reverse=True):
        if case["state"] in ("done", "stopped") and case["scenario"]:  # Nobody knows the right ending of the others
            groups.setdefault((case["version"], case.get("agent_version"), case["model"]), []).append(case)
    rows = []
    for (version, exact, model), ended in groups.items():
        judged = [c for c in ended if c.get("right") is not None and not c.get("model_failed")]
        rows.append({
            "version": version, "agent_version": exact, "model": model, "cases": len(judged), "cut_short": len(ended) - len(judged),
            "right": sum(c["right"] for c in judged), "false_successes": sum(c["false_success"] for c in judged),
            "cost_usd": round(sum(c["cost_usd"] for c in judged), 6),
            "median_seconds": round(statistics.median(c["seconds"] for c in judged), 1) if judged else None,
            "first": ended[-1]["started_at"], "last": ended[0]["started_at"],
        })
    return rows


def results(data: Dict[str, Any]) -> Dict[str, Any]:
    runs = data["runs"]
    versions = sorted({r["version"] for r in runs})
    scenarios = []
    for scenario in SCENARIOS:
        mine = [r for r in runs if r["scenario"] == scenario.id]
        if not mine:
            continue
        scenarios.append({
            "scenario": scenario.id, "title": scenario.title, "expected": scenario.ends,
            "planted_fault": mine[0]["planted_fault"],
            "versions": [
                {"version": number, "runs": len(group), "right": sum(r["right"] for r in group),
                 "false_successes": sum(r["false_success"] for r in group), "run_ids": [r["id"] for r in group]}
                for number in versions if (group := [r for r in mine if r["version"] == number])
            ],
        })
    return {
        "versions": [totals(n, [r for r in runs if r["version"] == n], data["recorded_at"]) for n in versions],
        "scenarios": scenarios,
    }
