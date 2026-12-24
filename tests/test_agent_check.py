"""The check of the agent in pull requests: when it runs, what it may spend, and when it fails. No real model is used here."""
import asyncio
import json
from pathlib import Path

import pytest
import yaml

from evals import agent_check
from evals.agent_check import BASELINE, CASES, WATCHED, chance_of, changed_since, run_all, verdict
from features.agents.model import ScriptedModel
from features.agents.scenarios import BY_ID as RECORDED

ROOT = Path(__file__).parent.parent
NOW = json.loads(BASELINE.read_text())


def runs(wrong=0, false=0, rounds=3):
    all_runs = [{"case": case, "right": True, "false_success": False} for _ in range(rounds) for case in CASES]
    for run in all_runs[:wrong]:
        run["right"] = False
    for run in all_runs[:false]:
        run.update(right=False, false_success=True)
    return all_runs


def test_what_makes_it_fail():
    assert verdict(runs(), NOW)[0] is None
    assert verdict(runs(wrong=2), NOW)[0] is None  # A few cases are noisy
    assert "clearly dropped" in verdict(runs(wrong=5), NOW)[0]
    assert "False success" in verdict(runs(false=1), NOW)[0]
    assert "says nothing" in verdict(runs()[:4], NOW)[0]


def test_only_full_rounds_are_compared_but_a_false_success_always_counts():
    part = runs()[:len(CASES) + 1]
    assert f"{len(CASES)} of {len(CASES)} (" in "\n".join(verdict(part, NOW)[1])
    part[-1].update(right=False, false_success=True)
    assert "False success" in verdict(part, NOW)[0]


def test_the_chance_is_that_of_fishers_exact_test():
    assert chance_of(30, 30, 80, 80) == 1
    assert chance_of(1, 4, 3, 4) == pytest.approx(17 / 70)  # The lady tasting tea


def test_the_current_version_is_recorded_for_every_case():
    assert set(NOW["cases"]) == set(CASES)
    assert not any(case["false_successes"] for case in NOW["cases"].values())  # Else every check would fail


def test_it_never_spends_more_than_its_cap(monkeypatch):
    async def dear(model, scenario, version, limits):
        await asyncio.sleep(0)
        return {"cost_usd": agent_check.KEPT_BACK_USD, "model_failed": False, "right": True, "false_success": False, "outcome": "fixed", "summary": ""}
    for module in (agent_check.agent_runs, agent_check.harder_runs):
        monkeypatch.setattr(module, "run_once", dear)
    found, spent, early = asyncio.run(run_all(None, 3, 0.02))
    assert spent <= 0.02 and len(found) == 11 and "cap" in early


def test_the_real_loop_with_the_scripted_model():
    found, spent, early = asyncio.run(run_all(ScriptedModel(), 1, 0.02))
    assert sorted(r["case"] for r in found) == sorted(CASES) and spent == 0 and early is None
    assert all(r["right"] for r in found if r["case"] in RECORDED)


def test_only_changes_to_the_agent_count(monkeypatch):
    old, new = "limits:\n  AGENT_MODEL: a\n  OTHER: 1\n", "limits:\n  AGENT_MODEL: a\n  OTHER: 2\n"

    def git(files, before, now):
        def answer(*args):
            return {"merge-base": "abc\n", "diff": files}.get(args[0]) or (now if args[1].startswith("HEAD") else before)
        return answer
    monkeypatch.setattr(agent_check, "_git", git("docs/a.md\nconfig.yaml\nfeatures/agents/scenarios.py\n", old, new))
    assert changed_since("origin/main") == []
    monkeypatch.setattr(agent_check, "_git", git("features/agents/help/values.md\n", old, new.replace(": a", ": b")))
    assert changed_since("origin/main") == ["features/agents/help/values.md", "AGENT_MODEL in config.yaml"]


def test_the_watched_settings_are_in_the_config():
    assert set(agent_check._agent_settings((ROOT / "config.yaml").read_text())) == set(agent_check.WATCHED_SETTINGS)


def test_the_workflow_keeps_the_token_from_forks_and_watches_the_same_files():
    workflow = yaml.safe_load((ROOT / ".github/workflows/agent-check.yml").read_text())
    starts = workflow[True]  # YAML reads "on" as true
    assert set(starts) == {"push", "workflow_dispatch"} and starts["push"]["branches-ignore"] == ["main"]
    assert {path.removesuffix("**") for path in starts["push"]["paths"]} == {*WATCHED, "config.yaml"}
    assert all((ROOT / path).exists() for path in WATCHED)
