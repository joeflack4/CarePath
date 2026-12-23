"""agent-metrics.yaml is valid, has every measure of the experiments, and a run can be compared with it."""
import importlib.util
import json
from pathlib import Path

import yaml

from features.experiments import EXPERIMENTS

ROOT = Path(__file__).parent.parent
spec = importlib.util.spec_from_file_location("check_metrics", ROOT / "scripts" / "check_metrics.py")
checker = importlib.util.module_from_spec(spec)
spec.loader.exec_module(checker)
CONFIG = yaml.safe_load((ROOT / "agent-metrics.yaml").read_text())


def test_the_file_is_valid():
    assert checker.problems(CONFIG) == []


def test_every_measure_of_an_experiment_has_an_entry():
    experiments = EXPERIMENTS.values() if isinstance(EXPERIMENTS, dict) else EXPERIMENTS
    measures = {m.id: m for experiment in experiments for m in experiment.measures}
    assert set(measures) <= set(CONFIG["metrics"])
    for id, measure in measures.items():
        assert CONFIG["metrics"][id]["title"] == measure.title


def test_a_run_is_compared_with_the_file(tmp_path, monkeypatch, capsys):
    run = {"run": {"measures": [{"id": "right", "successes": 30, "failures": 0}, {"id": "numbers", "successes": 20, "failures": 10}]}}
    (tmp_path / "run.json").write_text(json.dumps(run))
    monkeypatch.setattr("sys.argv", ["check_metrics.py", str(tmp_path / "run.json"), "--repo", str(ROOT)])
    assert checker.main() == 1  # Something is poor
    table = capsys.readouterr().out
    assert "| Gives the fact | 100.0% |" in table and "poor" in table


def test_the_api_gives_each_measure_its_values(combined_client):
    combined_client.post("/api/auth/login", json={"role": "admin"})
    experiments = combined_client.get("/api/experiments").json()["items"]
    measures = {m["id"]: m["targets"] for experiment in experiments for m in experiment["measures"]}
    for id, targets in measures.items():
        assert targets["acceptable"] == CONFIG["metrics"][id]["acceptable"] and targets["target"] == CONFIG["metrics"][id]["target"]
    assert measures["fixed"]["proposed"] and not measures["right"]["proposed"]
