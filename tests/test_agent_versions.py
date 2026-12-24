"""Which version of the clinic service agent runs, and what live cases say about each."""
import pytest

from features.agents import Settings
from features.agents.results import live
from features.agents.service_file import AGENT_VERSION, ALL_VERSIONS


def test_a_setting_chooses_the_version_of_new_cases(combined_client, monkeypatch):
    def start(**more):
        return combined_client.post("/api/agents/cases", json={"scenario": "never-sent", **more}).json()
    assert start()["version"] == combined_client.get("/api/agents/scenarios").json()["default_version"] == 2
    monkeypatch.setattr("features.agents.settings.AGENT_DEFAULT_VERSION", 1)
    first = start()
    assert (first["version"], first["agent_version"]) == (1, ALL_VERSIONS[1]) and start(version=2)["version"] == 2
    assert combined_client.get("/api/agents/scenarios").json()["default_version"] == 1
    live = combined_client.get("/api/agents/results").json()["live"]
    assert [(row["version"], row["agent_version"], row["cases"], row["right"]) for row in live] == [(2, ALL_VERSIONS[2], 2, 2), (1, ALL_VERSIONS[1], 1, 1)]
    assert not {"visitor", "id"} & set(live[0])


def test_only_a_version_that_exists_can_be_set():
    with pytest.raises(ValueError, match="has to be one of 1, 2"):
        Settings(AGENT_DEFAULT_VERSION=3)


def test_the_exact_version_covers_the_prompt_and_the_tools():
    assert ALL_VERSIONS[2] == AGENT_VERSION and ALL_VERSIONS[1].startswith("1-") and ALL_VERSIONS[1][2:] != ALL_VERSIONS[2][2:]


def test_live_totals():
    def case(day, **more):
        return {"scenario": "two-codes", "version": 2, "agent_version": "2-a", "model": "m", "state": "done", "right": True, "false_success": False, "model_failed": False,
                "cost_usd": 0.001, "seconds": 5.0, "started_at": f"2026-12-{day}", **more}
    older = case(20, seconds=9.0)
    del older["agent_version"]
    newest, before = live([older, case(22), case(23, right=False, false_success=True, seconds=7.0), case(24, state="waiting", right=None),
                           case(21, state="stopped", right=False, model_failed=True), case(21, state="stopped", right=None)])
    assert newest == {"version": 2, "agent_version": "2-a", "model": "m", "cases": 2, "cut_short": 2, "right": 1, "false_successes": 1,
                      "cost_usd": 0.002, "median_seconds": 6.0, "first": "2026-12-21", "last": "2026-12-23"}
    assert (before["agent_version"], before["cases"], before["cut_short"]) == (None, 1, 0)
    assert live([]) == [] and live([case(21, right=None)])[0]["median_seconds"] is None
    assert live([case(21, scenario=None, right=None)]) == []  # A patient's request
