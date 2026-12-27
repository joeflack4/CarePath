"""runs_on in deploy/targets.json: what scripts/targets.py accepts, and how it changes it."""
import copy
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from scripts import targets
from service_chat.config import Settings as ChatSettings

ROOT = Path(__file__).parent.parent
TARGETS = targets.load()


def script(file, *args):
    return subprocess.run([sys.executable, str(ROOT / "scripts" / "targets.py"), "--file", str(file), *args],
                          capture_output=True, text=True, timeout=60)


def test_the_committed_file():
    assert targets.problems(TARGETS) == []
    for name in ("staging", "uat", "cloudrun"):
        assert TARGETS[name]["runs_on"] == {"app": "cloudrun", "agents": "cloudrun"}
    aws = TARGETS["aws"]
    assert aws["enabled"] is False and aws["runs_on"] == {"app": "eks", "agents": "aws"}


def test_the_aws_deployment_has_what_its_cloud_run_side_needs():
    aws, others = TARGETS["aws"], [TARGETS[name] for name in ("staging", "uat", "cloudrun")]
    secrets = [*aws["secrets"].values(), *aws["agents"]["secrets"].values()]
    assert all(ref.startswith("carepath-demo-") for ref in secrets)
    assert aws["service"] not in [target["service"] for target in others]
    assert aws["env"]["DATA_STORE"] == "memory" and set(aws["env"]) <= set(ChatSettings.model_fields) | {
        "DATA_STORE", "TRUST_X_FORWARDED_FOR", "TRIAGE_MAX_PER_MINUTE", "TRIAGE_MAX_PER_DAY", "AGENT_CASES_PER_DAY", "AGENT_REVIEWS_PER_DAY"}
    # Money: ask Joe before raising these
    assert 0 < int(aws["env"]["TRIAGE_MAX_PER_DAY"]) <= 50 and int(aws["env"]["AGENT_CASES_PER_DAY"]) <= 20
    assert float(aws["agents"]["env"]["AGENTS_USD_PER_DAY"]) <= 0.1 and float(aws["agents"]["env"]["AGENTS_USD_PER_RUN"]) <= 0.01


@pytest.mark.parametrize("app", ["cloudrun", "eks"])
@pytest.mark.parametrize("agents", ["cloudrun", "aws"])
def test_the_aws_deployment_takes_all_four(tmp_path, app, agents):
    file = tmp_path / "targets.json"
    shutil.copy(targets.FILE, file)
    for part, value in (("app", app), ("agents", agents)):
        done = script(file, "set", "aws", part, value)
        assert done.returncode == 0, done.stderr
    assert json.loads(file.read_text())["aws"]["runs_on"] == {"app": app, "agents": agents}


def test_setting_what_is_set_changes_nothing(tmp_path):
    file = tmp_path / "targets.json"
    shutil.copy(targets.FILE, file)
    assert script(file, "set", "aws", "app", "eks").returncode == 0
    assert file.read_text() == targets.FILE.read_text()


@pytest.mark.parametrize("args, message", [
    (("set", "cloudrun", "app", "eks"), "only the aws deployment"), (("set", "staging", "app", "eks"), "only the aws deployment"),
    (("set", "aws", "app", "lambda"), "Usage"), (("set", "aws", "ingestion", "aws"), "Usage"),
    (("set", "prod", "app", "eks"), "Unknown deployment"),
    (("set", "staging", "agents", "aws"), "AGENTS_APP_KEY")])  # It has no keys of its own to share
def test_refused_changes(tmp_path, args, message):
    file = tmp_path / "targets.json"
    shutil.copy(targets.FILE, file)
    done = script(file, *args)
    assert done.returncode != 0 and message in done.stderr
    assert file.read_text() == targets.FILE.read_text()


@pytest.mark.parametrize("path, value, message", [
    (("aws", "runs_on", "agents"), "eks", "runs_on.agents"), (("aws", "runs_on", "extra"), "x", "exactly these keys"),
    (("aws", "region"), "x", "unknown key"), (("uat", "agents", "size"), "x", "unknown key"), (("prod",), {}, "unknown deployment"),
    (("aws", "enabled"), "yes", "true or false"), (("aws", "mongodb"), "atlas", "mongodb")])
def test_unknown_keys_and_values_are_refused(path, value, message):
    changed = copy.deepcopy(TARGETS)
    place = changed
    for key in path[:-1]:
        place = place[key]
    place[path[-1]] = value
    assert any(message in problem for problem in targets.problems(changed))
