"""scripts/cloudrun.sh with a stand-in for gcloud: what each target's agent service and app are given. Needs bash, jq and openssl."""
import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent
TARGETS = json.loads((ROOT / "deploy" / "targets.json").read_text())
pytestmark = pytest.mark.skipif(not all(map(shutil.which, ("bash", "jq", "openssl"))), reason="needs bash, jq and openssl")

GCLOUD = r"""#!/usr/bin/env bash
# Keeps what is deployed, and answers "describe" from it
if [ "$2" = "deploy" ]; then
  printf '%s\n' "$@" > "$KEPT/$3.args"
  while [ $# -gt 0 ]; do if [ "$1" = "--env-vars-file" ]; then cp "$2" "$KEPT/last.env"; fi; shift; done
elif [[ "$*" == *"--format json"* ]]; then
  jq '{spec: {template: {spec: {containers: [{env: (to_entries | map({name: .key, value}))}]}}}}' "$KEPT/$4.env"
else
  echo "image-of-$4"
fi
"""


@pytest.fixture
def run(tmp_path):
    """Runs the script, and returns what it printed and what was deployed: the arguments and the settings."""
    (tmp_path / "bin").mkdir()
    for name, text in (("gcloud", GCLOUD), ("curl", "#!/bin/sh\n")):
        (tmp_path / "bin" / name).write_text(text)
        (tmp_path / "bin" / name).chmod(0o755)

    def call(action, target, image="", cwd=ROOT, **extra):
        return subprocess.run(["bash", "scripts/cloudrun.sh", action, target, image], cwd=cwd, capture_output=True, text=True, timeout=30, env={
            **os.environ, "PATH": f"{tmp_path / 'bin'}:{os.environ['PATH']}", "KEPT": str(tmp_path), "PROJECT_ID": "p", "PROJECT_NUMBER": "1",
            "REGION": "r", "RUNTIME_SA": "app@p", "BUILDER_SA": "builder@p", "GITHUB_ACTIONS": "true", "GITHUB_OUTPUT": str(tmp_path / "output"),
            "AWS_AGENTS_URL": "", "APP_ON_AWS_URL": "", **extra})

    def run(action, target, image="", service=None, **extra):
        done = call(action, target, image, **extra)
        assert done.returncode == 0, done.stderr
        name = service or TARGETS[target]["service"]
        shutil.move(tmp_path / "last.env", tmp_path / f"{name}.env")
        return done.stdout, (tmp_path / f"{name}.args").read_text().splitlines(), json.loads((tmp_path / f"{name}.env").read_text())
    run.call, run.folder = call, tmp_path
    return run


@pytest.fixture
def copy_of(tmp_path):
    """A copy of the script and its files, with the aws deployment switched on and each part where the test says."""
    def make(app, agents, enabled=True):
        root = tmp_path / f"copy-{app}-{agents}"
        for name in ("scripts/cloudrun.sh", "config.yaml"):
            (root / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(ROOT / name, root / name)
        changed = json.loads(json.dumps(TARGETS))
        changed["aws"].update(enabled=enabled, runs_on={"app": app, "agents": agents})
        (root / "deploy").mkdir(exist_ok=True)
        (root / "deploy" / "targets.json").write_text(json.dumps(changed))
        return root
    return make


def after(args, flag):
    return args[args.index(flag) + 1]


def test_staging_gets_new_keys_at_each_deploy_and_no_secret(run):
    name = TARGETS["staging"]["agents"]["service"]
    printed, args, env = run("agents", "staging", "an-image", name)
    keys = {env["AGENTS_APP_KEY"], env["AGENTS_PASS_KEY"]}
    assert len(keys) == 2 and all(len(key) == 64 for key in keys)
    assert all(f"::add-mask::{key}\n" in printed and printed.count(key) == 1 for key in keys) and not keys & set(args)
    assert "--clear-secrets" in args and "--set-secrets" not in args
    assert after(args, "--service-account") == "app@p" and after(args, "--image") == "an-image"
    app = "https://carepath-staging-1.r.run.app"
    assert (env["AGENTS_MODEL"], env["AGENTS_MODEL_URL"], env["AGENTS_TOOLS_URL"]) == ("scripted", f"{app}/agent-model", f"{app}/agent-tools")
    assert env["AGENTS_MODEL_API_KEY"] == env["AGENTS_APP_KEY"] and "AGENTS_BACKUP_MODELS" not in env

    printed, args, app_env = run("deploy", "staging")
    assert (app_env["AGENT_SERVICE_APP_KEY"], app_env["AGENT_SERVICE_PASS_KEY"]) == (env["AGENTS_APP_KEY"], env["AGENTS_PASS_KEY"])
    assert app_env["AGENT_SERVICE_URL"] == f"https://{name}-1.r.run.app" and app_env["DEFAULT_LLM_MODE"] == "mock"
    assert not any(key in printed or key in " ".join(args) for key in keys)
    assert "AGENT" not in after(args, "--set-secrets").replace("AGENTS_DATABASE_URL", "")

    assert run("agents", "staging", "", name)[2]["AGENTS_APP_KEY"] not in keys


@pytest.mark.parametrize("target", ["uat", "cloudrun"])
def test_the_others_get_their_keys_from_secret_manager(run, target):
    agents = TARGETS[target]["agents"]
    _, args, env = run("agents", target, "", agents["service"])
    assert after(args, "--set-secrets") == ",".join(f"{name}={ref}" for name, ref in agents["secrets"].items())
    assert after(args, "--service-account") == f"{agents['identity']}@p.iam.gserviceaccount.com" and after(args, "--source") == "agents"
    assert not set(agents["secrets"]) & set(env) and ":" in env["AGENTS_MODEL"] and "AGENTS_MODEL_URL" not in env
    _, args, env = run("deploy", target)
    assert f"AGENT_SERVICE_APP_KEY={agents['secrets']['AGENTS_APP_KEY']}" in after(args, "--set-secrets")
    assert f"AGENT_SERVICE_PASS_KEY={agents['secrets']['AGENTS_PASS_KEY']}" in after(args, "--set-secrets")
    assert "AGENT_SERVICE_URL" in env and not {"AGENT_SERVICE_APP_KEY", "AGENT_SERVICE_PASS_KEY"} & set(env)


AGENTS = TARGETS["aws"]["agents"]
APP, KEYS = TARGETS["aws"]["service"], ("AGENTS_APP_KEY", "AGENTS_PASS_KEY")
ON_AWS = "https://d111.cloudfront.net"


def test_aws_both_on_cloud_run(run, copy_of):
    root = copy_of("cloudrun", "cloudrun")
    _, _, env = run("agents", "aws", "", AGENTS["service"], cwd=root)
    assert env["AGENTS_TOOLS_URL"] == f"https://{APP}-1.r.run.app/agent-tools"
    _, args, env = run("deploy", "aws", cwd=root)
    assert env["AGENT_SERVICE_URL"] == f"https://{AGENTS['service']}-1.r.run.app"
    assert f"AGENT_SERVICE_APP_KEY={AGENTS['secrets']['AGENTS_APP_KEY']}" in after(args, "--set-secrets")


def test_aws_app_on_cloud_run_agents_on_aws(run, copy_of):
    root = copy_of("cloudrun", "aws")
    done = run.call("agents", "aws", cwd=root)
    assert done.returncode == 0 and "run on AWS" in done.stdout and not list(run.folder.glob("*.args"))
    done = run.call("deploy", "aws", cwd=root)
    assert done.returncode != 0 and "AWS_AGENTS_URL" in done.stdout and not list(run.folder.glob("*.args"))
    _, args, env = run("deploy", "aws", cwd=root, AWS_AGENTS_URL=f"{ON_AWS}/agents-service")
    assert env["AGENT_SERVICE_URL"] == f"{ON_AWS}/agents-service"
    for setting, name in zip(("AGENT_SERVICE_APP_KEY", "AGENT_SERVICE_PASS_KEY"), KEYS):
        assert f"{setting}={AGENTS['secrets'][name]}" in after(args, "--set-secrets")


def test_aws_app_on_eks_agents_on_cloud_run(run, copy_of):
    root = copy_of("eks", "cloudrun")
    done = run.call("deploy", "aws", cwd=root, APP_ON_AWS_URL=ON_AWS)
    assert done.returncode != 0 and "EKS" in done.stdout + done.stderr and not list(run.folder.glob("*.args"))
    done = run.call("agents", "aws", cwd=root)
    assert done.returncode != 0 and "APP_ON_AWS_URL" in done.stdout
    _, args, env = run("agents", "aws", "", AGENTS["service"], cwd=root, APP_ON_AWS_URL=ON_AWS)
    assert env["AGENTS_TOOLS_URL"] == f"{ON_AWS}/agent-tools"
    assert after(args, "--set-secrets") == ",".join(f"{name}={ref}" for name, ref in AGENTS["secrets"].items())


def test_aws_both_on_aws_deploys_nothing_here(run, copy_of):
    root = copy_of("eks", "aws")
    assert run.call("agents", "aws", cwd=root).returncode == 0
    assert run.call("deploy", "aws", cwd=root).returncode != 0
    assert not list(run.folder.glob("*.args"))


@pytest.mark.parametrize("action", ["agents", "deploy"])
def test_aws_switched_off_deploys_nothing(run, copy_of, action):
    done = run.call(action, "aws", cwd=copy_of("cloudrun", "cloudrun", enabled=False))
    assert done.returncode != 0 and "switched off" in done.stdout + done.stderr and not list(run.folder.glob("*.args"))


@pytest.mark.parametrize("target", ["staging", "uat", "cloudrun"])
def test_the_addresses_on_aws_change_nothing_for_the_others(run, target):
    """With everything on Cloud Run, what is deployed is the same as before runs_on: the two new variables aren't read."""
    name = TARGETS[target]["agents"]["service"]
    def deployed(**extra):
        agents, app = run("agents", target, "", name, **extra), run("deploy", target, **extra)
        hidden = ("AGENTS_APP_KEY", "AGENTS_PASS_KEY", "AGENTS_MODEL_API_KEY", "AGENT_SERVICE_APP_KEY", "AGENT_SERVICE_PASS_KEY")
        return [(args[args.index("deploy"):][:2], {k: v for k, v in env.items() if k not in hidden},
                 [a for a in args if "tmp" not in a]) for _, args, env in (agents, app)]
    before = deployed()
    assert deployed(AWS_AGENTS_URL="https://other", APP_ON_AWS_URL="https://other") == before
