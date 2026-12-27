"""
The data hub's Airflow: its DAGs, its watchers and its start script (service_hub/airflow).

The DAG tests need Airflow with the Kafka provider, which isn't one of this environment's packages, so they're skipped
without it. In the image: docker run --rm --entrypoint bash -v "$PWD/tests:/opt/app/tests:ro" carepath-hub-airflow:local -c
'pip install -q pytest && python -m pytest --noconftest -p no:cacheprovider /opt/app/tests/test_hub_dags.py'
"""
import importlib.util
import json
import os
import runpy
import sys
from pathlib import Path

import pytest

AIRFLOW = Path(__file__).resolve().parent.parent / "service_hub" / "airflow"
TOPIC_DAGS = {"hl7_results": "hl7", "eligibility": "eligibility", "claims": "claim"}

needs_airflow = pytest.mark.skipif(importlib.util.find_spec("airflow") is None, reason="Airflow isn't installed")

spec = importlib.util.spec_from_file_location("hub_airflow_start", AIRFLOW / "start.py")
start = importlib.util.module_from_spec(spec)
spec.loader.exec_module(start)


def test_each_watcher_has_a_consumer_group_of_its_own(monkeypatch):
    monkeypatch.setattr(os, "environ", {"HUB_KAFKA": "kafka:9092"})
    runpy.run_path(str(AIRFLOW / "config" / "airflow_local_settings.py"))
    made = {name: json.loads(value)["extra"] for name, value in os.environ.items() if name.startswith("AIRFLOW_CONN_")}
    assert {extra["group.id"] for extra in made.values()} == {f"airflow-watch-{kind}" for kind in TOPIC_DAGS.values()}
    for extra in made.values():
        assert extra["bootstrap.servers"] == "kafka:9092" and extra["enable.auto.commit"] is False


def test_secrets_may_come_from_files(tmp_path):
    (tmp_path / "HUB_AIRFLOW_DATABASE_URL").write_text("postgresql://a:b@db/airflow\n")
    (tmp_path / "HUB_AIRFLOW_JWT_SECRET").write_text("j" * 40)
    made = start.settings({"SECRETS_DIR": str(tmp_path)}, "scheduler")
    assert made["AIRFLOW__DATABASE__SQL_ALCHEMY_CONN"] == "postgresql+psycopg2://a:b@db/airflow"
    assert made["AIRFLOW__API_AUTH__JWT_SECRET"] == made["AIRFLOW__API__SECRET_KEY"] == "j" * 40


def test_the_parts_need_a_secret_that_they_share_and_one_container_makes_its_own():
    database = {"AIRFLOW__DATABASE__SQL_ALCHEMY_CONN": "postgresql+psycopg2://a:b@db/airflow"}
    with pytest.raises(SystemExit, match="JWT"):
        start.settings(dict(database), "scheduler")
    assert len(start.settings(dict(database), "all")["AIRFLOW__API_AUTH__JWT_SECRET"]) >= 32


def test_the_page_needs_a_password(tmp_path):
    path = tmp_path / "passwords.json"
    environment = {"AIRFLOW__CORE__SIMPLE_AUTH_MANAGER_PASSWORDS_FILE": str(path)}
    with pytest.raises(SystemExit, match="HUB_AIRFLOW_PASSWORD"):
        start.write_password(environment)
    start.write_password({**environment, "HUB_AIRFLOW_PASSWORD": "a password"})
    assert json.loads(path.read_text()) == {"admin": "a password"} and path.stat().st_mode & 0o777 == 0o600


def test_when_one_part_ends_they_all_do():
    forever = [sys.executable, "-c", "import time; time.sleep(60)"]
    assert start.supervise([forever, [sys.executable, "-c", "pass"]], dict(os.environ)) == 1


@pytest.fixture(scope="module")
def dags():
    sys.path.insert(0, str(AIRFLOW / "config"))  # As Airflow does with its config folder
    from airflow.dag_processing.dagbag import DagBag

    bag = DagBag(str(AIRFLOW / "dags"))
    assert not bag.import_errors
    return bag.dags


def after(dag, task_id):
    return dag.get_task(task_id).downstream_task_ids


@needs_airflow
def test_there_are_four_dags_that_run_one_at_a_time(dags):
    assert set(dags) == {*TOPIC_DAGS, "data_checks"}
    for dag in dags.values():
        assert dag.max_active_runs == 1 and not dag.catchup
        assert dag.timetable.batch_asset_events  # Else one run for each message
        for task in dag.tasks:
            assert task.execution_timeout
            assert task.retries == 2


@needs_airflow
@pytest.mark.parametrize("dag_id", TOPIC_DAGS)
def test_a_topics_dag_runs_the_steps_in_order(dags, dag_id):
    dag, kind = dags[dag_id], TOPIC_DAGS[dag_id]
    order = ["consume", "validate", "map_to_fhir", "load", "finish"]
    assert set(dag.task_ids) == {*order, "failed"}
    for first, then in zip(order, order[1:]):
        assert then in after(dag, first)
    for name in order[:-1]:
        command = dag.get_task(name).bash_command
        assert "-m service_hub.steps" in command and f"--kind {kind}" in command and '--run "$HUB_RUN"' in command
        assert "failed" in after(dag, name)
    assert dag.get_task("finish").trigger_rule == "none_failed" and dag.get_task("failed").trigger_rule == "one_failed"
    assert [asset.name for asset in dag.get_task("load").outlets] == [f"hub_loaded_{kind}"]


@needs_airflow
@pytest.mark.parametrize("dag_id", TOPIC_DAGS)
def test_a_new_message_starts_the_dag_and_so_does_a_slow_clock(dags, dag_id):
    timetable = dags[dag_id].timetable
    (asset,) = timetable.asset_condition.objects
    (watcher,) = asset.watchers
    assert watcher.trigger.topics == [f"intake.{'claims' if dag_id == 'claims' else TOPIC_DAGS[dag_id]}"]
    assert watcher.trigger.kafka_config_id == f"hub_watch_{TOPIC_DAGS[dag_id]}"
    assert type(timetable).__name__ == "AssetOrTimeSchedule"


@needs_airflow
def test_data_checks_builds_takes_out_and_tests(dags):
    dag = dags["data_checks"]
    assert {asset.name for asset in dag.timetable.asset_condition.objects} == {f"hub_loaded_{k}" for k in TOPIC_DAGS.values()}
    assert "quarantine" in after(dag, "dbt_build") and "dbt_test" in after(dag, "quarantine") and "finish" in after(dag, "dbt_test")
    assert "--findings-ok build" in dag.get_task("dbt_build").bash_command
    assert "run.py test" in dag.get_task("dbt_test").bash_command and "--findings-ok" not in dag.get_task("dbt_test").bash_command
