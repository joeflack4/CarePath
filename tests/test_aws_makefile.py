"""The Makefile's AWS targets with stand-ins for terraform, aws, kubectl and docker. No AWS."""
import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent
ACCOUNT = "123456789012"
pytestmark = pytest.mark.skipif(not shutil.which("make"), reason="needs make")

# Says how it was called and in which region, and prints what holds an account id
STUB = f"""#!/bin/sh
echo "$(basename "$0") $*" >> "$CALLS"
echo "region=$AWS_REGION" >> "$CALLS"
echo "arn:aws:eks:us-east-1:{ACCOUNT}:cluster/x {ACCOUNT}.dkr.ecr.us-east-1.amazonaws.com/carepath-db-api"
"""


@pytest.fixture
def make(tmp_path):
    for name in ("Makefile", "Makefile.load_tests", "deploy/targets.json"):
        (tmp_path / name).parent.mkdir(exist_ok=True)
        shutil.copy(ROOT / name, tmp_path / name)
    for root in ("demo", "budget"):
        (tmp_path / "infra" / "terraform" / "envs" / root).mkdir(parents=True)
    (tmp_path / "bin").mkdir()
    for name in ("terraform", "aws", "kubectl", "docker"):
        (tmp_path / "bin" / name).write_text(STUB)
        (tmp_path / "bin" / name).chmod(0o755)

    def make(*args, dotenv="DEPLOY_AWS_REGION=us-east-2\nDEPLOY_AWS_PROFILE=someone\n", **env):
        (tmp_path / ".env").write_text(dotenv)
        calls = tmp_path / "calls"
        calls.write_text("")
        done = subprocess.run(["make", *args], cwd=tmp_path, capture_output=True, text=True, timeout=60,
                              env={"PATH": f"{tmp_path / 'bin'}:{os.environ['PATH']}", "CALLS": str(calls), **env})
        return done, calls.read_text()
    return make


def test_the_status_shows_no_account_id(make):
    done, calls = make("aws-status", dotenv=f"DEPLOY_AWS_REGION=us-east-1\nDEPLOY_AWS_PROFILE=Admin-{ACCOUNT}\n")
    assert done.returncode == 0, done.stderr
    assert "<account>.dkr.ecr" in done.stdout and "kubectl get" in calls
    assert ACCOUNT not in done.stdout + done.stderr


@pytest.mark.parametrize("args, env", [(("DEPLOY_AWS_REGION=us-east-1",), {}), ((), {"DEPLOY_AWS_REGION": "us-east-1"})])
def test_the_shell_and_the_command_line_win_over_env_file(make, args, env):
    done, calls = make("aws-status", *args, **env)
    assert done.returncode == 0, done.stderr
    assert "region=us-east-1" in calls and "us-east-2" not in calls
    assert "--region us-east-1" in calls  # kubectl's configuration too
    assert "region=us-east-2" in make("aws-status")[1]


@pytest.mark.parametrize("target", ["aws-plan", "aws-down", "aws-budget"])
@pytest.mark.parametrize("dotenv, missing", [
    (f"DEPLOY_AWS_REGION=us-east-1\nDEPLOY_AWS_ACCOUNT_ID={ACCOUNT}\n", "DEPLOY_AWS_PROFILE"),
    ("DEPLOY_AWS_REGION=us-east-1\nDEPLOY_AWS_PROFILE=someone\n", "DEPLOY_AWS_ACCOUNT_ID")])
def test_nothing_runs_without_saying_which_account(make, target, dotenv, missing):
    # aws-plan also wants the switch on, which is another matter
    args = ["-o", "require-aws-on", target, "limit=5", "email=a@example.com"]
    done, calls = make(*args, dotenv=dotenv)
    assert done.returncode != 0 and missing in done.stdout + done.stderr
    assert not calls and ACCOUNT not in done.stdout + done.stderr


def test_the_account_is_passed_and_not_shown(make):
    done, calls = make("aws-budget", "limit=5", "email=a@example.com", "yes=1",
                       dotenv=f"DEPLOY_AWS_REGION=us-east-1\nDEPLOY_AWS_PROFILE=someone\nDEPLOY_AWS_ACCOUNT_ID={ACCOUNT}\n")
    assert done.returncode == 0, done.stderr
    assert f"-var aws_account_id={ACCOUNT}" in calls
    echoed = [line for line in done.stdout.splitlines() if "terraform" in line]
    assert not echoed, "make shows the command, with the account in it"
