"""
The data hub's DAGs (docs/design-data-hub.md): one for each topic, started by new messages, and data_checks, started by
what they load. The work is in commands of the hub's own environment (/opt/hub), so these files stay short.
"""
import os
from datetime import timedelta

from airflow.providers.standard.operators.bash import BashOperator
from airflow.sdk import DAG, Asset, AssetOrTimeSchedule, AssetTriggeredTimetable, AssetWatcher, CronTriggerTimetable
from hub_watch import TopicTrigger  # From Airflow's config folder, where the triggerer finds it too

PYTHON = os.environ.get("HUB_PYTHON", "/opt/hub/bin/python")
CODE = os.environ.get("HUB_CODE", "/opt/app")
# In case a watcher misses something, and to take up what a failed run left behind
SAFETY = os.environ.get("HUB_SAFETY_CRON", "*/10 * * * *")
SKIP = 99  # The exit code that skips a task, and so what comes after it

STEPS = f'"{PYTHON}" -m service_hub.steps'
DBT = f'"{PYTHON}" service_hub/dbt/run.py'
RETRIES = {"retries": 2, "retry_delay": timedelta(seconds=5), "execution_timeout": timedelta(minutes=5)}


def task(name: str, command: str, env: dict = None, **more) -> BashOperator:
    """A command run in the hub's code, with this run's name in $HUB_RUN."""
    return BashOperator(task_id=name, bash_command=command, cwd=CODE, append_env=True, skip_on_exit_code=SKIP,
                        env={"HUB_RUN": "{{ dag.dag_id }}:{{ run_id }}", **(env or {})}, **more)


def step(name: str, arguments: str) -> str:
    return f'{STEPS} {name} --run "$HUB_RUN"{arguments}'


def only_with(command: str, word: str) -> str:
    """Run the step, and skip what follows if its counts, the last line, don't have `word`."""
    return f'out=$({command}) || exit 1\necho "$out"\ncase "$out" in *\'"{word}"\'*) ;; *) exit {SKIP} ;; esac'


def endings(steps: list, arguments: str) -> None:
    """`finish` closes the run in hub.runs when all went well, and `failed` when a step didn't."""
    steps[-1] >> task("finish", step("finish", arguments), trigger_rule="none_failed", **RETRIES)
    steps >> task("failed", step("finish", f"{arguments} --failed"), trigger_rule="one_failed", **RETRIES)


def topic_dag(dag_id: str, kind: str) -> DAG:
    topic = f"intake.{'claims' if kind == 'claim' else kind}"
    # The three watchers take turns in the triggerer, so none may wait long in its turn
    trigger = TopicTrigger(topics=[topic], kafka_config_id=f"hub_watch_{kind}", poll_timeout=0.1)
    arrivals = Asset(f"hub_{topic.replace('.', '_')}", watchers=[AssetWatcher(name=f"watch_{kind}", trigger=trigger)])
    # Batched: all that arrived while a run was busy makes one more run, not one for each message
    schedule = AssetOrTimeSchedule(timetable=CronTriggerTimetable(SAFETY, timezone="UTC"), assets=[arrivals], batch_asset_events=True)
    with DAG(dag_id, schedule=schedule,
             catchup=False, max_active_runs=1, tags=["data-hub"], doc_md=f"Takes what's new in `{topic}` into the database.") as dag:
        of_kind = f" --kind {kind}"
        # A run that a message started, with nothing left to take, stops here. A safety run or a retry goes on: a run that
        # failed may have left records half way
        consume = task("consume", "\n".join((
            f"out=$({step('consume', of_kind)}) || exit 1", 'echo "$out"',
            'case "$out" in *\'"consumed"\'*) exit 0 ;; esac',
            f'if [ -n "$MAY_SKIP" ]; then exit {SKIP}; fi',
        )), env={"MAY_SKIP": "{{ 'yes' if run_id.startswith('asset_triggered__') and ti.try_number == 1 else '' }}"}, **RETRIES)
        validate = task("validate", step("validate", of_kind), **RETRIES)
        map_to_fhir = task("map_to_fhir", step("map", of_kind), **RETRIES)
        # Only a load that stored something says so, and that starts the checks
        load = task("load", only_with(step("load", of_kind), "loaded"), outlets=[Asset(f"hub_loaded_{kind}")], **RETRIES)
        consume >> validate >> map_to_fhir >> load
        endings([consume, validate, map_to_fhir, load], of_kind)
    return dag


def checks_dag() -> DAG:
    loaded = Asset("hub_loaded_hl7") | Asset("hub_loaded_eligibility") | Asset("hub_loaded_claim")
    slow = {**RETRIES, "execution_timeout": timedelta(minutes=10)}
    schedule = AssetTriggeredTimetable(assets=loaded, batch_asset_events=True)
    with DAG("data_checks", schedule=schedule, catchup=False, max_active_runs=1, tags=["data-hub"],
             doc_md="Builds the tables with dbt, takes out the records that fail its tests, then the tests must pass.") as dag:
        # A failed test is a finding, which the quarantine acts on. A dbt error fails the task
        build = task("dbt_build", f"{DBT} --findings-ok build", **slow)
        quarantine = task("quarantine", step("quarantine", ""), **RETRIES)
        # "build" skipped the tables after a failed test, so they're made again first. Something bad may have been loaded
        # since the quarantine: then once more
        again = f"{DBT} run && {DBT} test"
        test = task("dbt_test", f"{again} || {{ {step('quarantine', '')} && {again}; }}", **slow)
        build >> quarantine >> test
        endings([build, quarantine, test], " --dag data_checks")
    return dag


hl7_results = topic_dag("hl7_results", "hl7")
eligibility = topic_dag("eligibility", "eligibility")
claims = topic_dag("claims", "claim")
data_checks = checks_dag()
