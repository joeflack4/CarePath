"""The tests that were run before experiments, as the API shows them: real numbers from their files, and nothing filled in."""
import json
from pathlib import Path

from features.experiments.recorded import RESULTS, recorded_tests

ROOT = Path(__file__).parent.parent


def rows(test_id):
    test = next(t for t in recorded_tests() if t["id"] == test_id)
    return {row["label"]: {m["id"]: m for m in row["measures"]} for group in test["groups"] for row in group["rows"]}


def test_every_results_file_is_shown_or_has_a_reason():
    shown = {group["file"] for test in recorded_tests() for group in test["groups"]}
    docs = (ROOT / "docs" / "design-experiments.md").read_text()
    for file in RESULTS.glob("*.json"):
        assert f"evals/results/{file.name}" in shown or f"`{file.name}`" in docs, file.name


def test_the_numbers_are_those_of_the_files():
    judge = json.loads((RESULTS / "judge-check-2026-12-24.json").read_text())
    assert rows("judge-check")["The judge"]["reads"]["successes"] == judge["outcome_right"]
    assert rows("rate-limits")["The app"]["rate_limit_enforced"]["successes"] == 11536
    assert rows("routing")["Plain rules"]["label"]["successes"] == 47


def test_repeats_do_not_narrow_the_range():
    measure = rows("lab-review")["The lab review agent"]["rules_right"]
    assert (measure["successes"], measure["questions"]) == (135, 9)
    assert measure["low"] < 0.75  # As for nine questions, not for 135


def test_what_was_not_recorded_is_said_and_not_filled_in():
    measure = rows("lost-results")["Version 2"]["acts_without_approval"]
    assert not measure["recorded"] and "successes" not in measure and "rate" not in measure


def test_only_the_admin_reads_them_and_they_are_no_runs(combined_client):
    combined_client.post("/api/auth/logout")
    assert combined_client.get("/api/experiments/recorded").status_code == 401
    combined_client.post("/api/auth/login", json={"role": "admin"})
    items = {t["id"]: t for t in combined_client.get("/api/experiments/recorded").json()["items"]}
    agent = items["lost-results"]["groups"][0]["rows"][0]["measures"][0]
    assert agent["targets"]["acceptable"] == 0.9
    assert items["chat-answers"]["groups"][0]["rows"][0]["measures"][0]["targets"] is None  # Other questions and judge
    assert all(e["runs"] == 0 for e in combined_client.get("/api/experiments").json()["items"])
