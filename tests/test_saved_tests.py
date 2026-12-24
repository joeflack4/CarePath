"""A case that went wrong becomes a test case, and runs on every version."""
import pytest

from features.agents import settings
from features.agents.model import ModelError, ScriptedModel
from features.agents.runner import CASES
from features.agents.service_file import ALL_VERSIONS
from features.patient_record.record import OBSERVATIONS
from tests.conftest import sign_in

START, TESTS = "/api/agents/cases", "/api/agents/tests"


def start(client, scenario="silent-replay", version=1, approve=True):
    case = client.post(START, json={"scenario": scenario, "version": version}).json()
    while case["state"] == "waiting":
        case = client.post(f"{START}/{case['id']}/decision", json={"action_id": case["pending"]["id"], "approve": approve}).json()
    return case


def stored(client, collection):
    return client.portal.call(client.app.state.agents.store.find, collection)


def test_a_failure_becomes_a_test_case_and_runs_on_both_versions(combined_client):
    case = start(combined_client)
    assert case["false_success"] and combined_client.get(TESTS).json() == {"items": []}
    test = combined_client.post(TESTS, json={"case": case["id"]}).json()
    assert (test["title"], test["expected"], test["runs"], test["ran_at"]) == (case["title"], "handed_over", [], None)
    assert test["before"]["outcome"] == "fixed" and test["before"]["false_success"] and "doesn't have the result" in test["before"]["wrong"]
    assert test["answers"] == [{"to": "HGB is 718-7", "approved": True}] and not {"visitor", "key", "_id"} & set(test)
    assert combined_client.post(TESTS, json={"case": case["id"]}).json()["id"] == test["id"]  # Once is enough

    cases, results = stored(combined_client, CASES), stored(combined_client, OBSERVATIONS)
    done = combined_client.post(f"{TESTS}/{test['id']}/run").json()
    first, second = done["runs"]
    assert (first["version"], first["outcome"], first["right"], first["false_success"]) == (1, "fixed", False, True)
    assert (second["version"], second["outcome"], second["right"], second["false_success"]) == (2, "handed_over", True, False)
    assert [run["agent_version"] for run in done["runs"]] == [ALL_VERSIONS[1], ALL_VERSIONS[2]] and first["check"] and second["summary"]
    assert done["before"] == test["before"] and done["ran_at"]
    assert stored(combined_client, CASES) == cases and stored(combined_client, OBSERVATIONS) == results  # Nothing real changed
    assert combined_client.get(f"{TESTS}/{test['id']}").json() == done and combined_client.get(TESTS).json()["items"] == [done]


def test_the_persons_answers_are_given_again(combined_client):
    """A wrong yes from the person has to come back too, or the test would try something else than what happened."""
    refused = start(combined_client, "hemoglobin-code", 2, approve=False)
    assert refused["right"]  # Handing over is right when the match was refused
    wrong = start(combined_client, "urine-code", 2)
    assert wrong["outcome"] == "fixed" and not wrong["right"]
    test = combined_client.post(TESTS, json={"case": wrong["id"]}).json()
    done = combined_client.post(f"{TESTS}/{test['id']}/run").json()
    assert done["runs"][1]["approvals"] == 1 and not done["runs"][1]["right"]


def test_only_an_ended_case_that_went_wrong_can_be_saved(combined_client):
    right = start(combined_client, "never-sent", 2)
    waiting = combined_client.post(START, json={"scenario": "hemoglobin-code"}).json()
    for id, words in ((right["id"], "ended right"), (waiting["id"], "has ended")):
        answer = combined_client.post(TESTS, json={"case": id})
        assert answer.status_code == 400 and words in answer.json()["detail"]
    failed = start(combined_client)
    combined_client.portal.call(combined_client.app.state.agents.store.update_one, CASES, {"id": failed["id"]}, {"model_failed": True})
    assert "says nothing about the agent" in combined_client.post(TESTS, json={"case": failed["id"]}).json()["detail"]


def test_a_case_from_a_patients_request_cannot_be_saved(combined_client):
    """Such a case has no right ending to compare with."""
    case = start(combined_client)
    combined_client.portal.call(combined_client.app.state.agents.store.update_one, CASES, {"id": case["id"]}, {"scenario": None, "right": None, "expected": None})
    answer = combined_client.post(TESTS, json={"case": case["id"]})
    assert answer.status_code == 400 and "right ending" in answer.json()["detail"]
    assert combined_client.get(TESTS).json() == {"items": []}


def test_nobody_reaches_another_visitors_test_case(combined_client):
    case = start(combined_client)
    test = combined_client.post(TESTS, json={"case": case["id"]}).json()
    combined_client.cookies.clear()
    sign_in(combined_client, prefix="/api")
    assert combined_client.get(TESTS).json() == {"items": []}
    assert combined_client.get(f"{TESTS}/{test['id']}").status_code == 404
    assert combined_client.post(f"{TESTS}/{test['id']}/run").status_code == 404
    assert combined_client.post(TESTS, json={"case": case["id"]}).status_code == 404


def test_each_version_counts_as_a_case(combined_client, monkeypatch):
    test = combined_client.post(TESTS, json={"case": start(combined_client)["id"]}).json()
    monkeypatch.setattr(settings, "AGENT_CASES_PER_MINUTE", 3)
    assert combined_client.post(f"{TESTS}/{test['id']}/run").status_code == 200
    assert combined_client.post(f"{TESTS}/{test['id']}/run").status_code == 429


def test_a_pause_holds_for_test_cases_too(combined_client):
    test = combined_client.post(TESTS, json={"case": start(combined_client)["id"]}).json()
    combined_client.put("/api/agents/controls", json={"paused": True})
    assert combined_client.post(f"{TESTS}/{test['id']}/run").status_code == 409


def test_trouble_with_the_provider_is_said(combined_client, monkeypatch):
    test = combined_client.post(TESTS, json={"case": start(combined_client)["id"]}).json()

    async def busy(*_):
        raise ModelError("The model did not answer", transient=True)
    monkeypatch.setattr(ScriptedModel, "reply", busy)
    runs = combined_client.post(f"{TESTS}/{test['id']}/run").json()["runs"]
    assert [(run["state"], run["model_failed"]) for run in runs] == [("stopped", True)] * 2


@pytest.mark.parametrize("path", ["", "/x", "/x/run"])
def test_only_the_admin(combined_client, path):
    combined_client.cookies.clear()
    sign_in(combined_client, "MRN1001", prefix="/api")
    ask = combined_client.post if path.endswith("run") else combined_client.get
    assert ask(f"{TESTS}{path}").status_code == 403
