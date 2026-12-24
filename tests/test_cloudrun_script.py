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

    def run(action, target, image="", service=None):
        done = subprocess.run(["bash", "scripts/cloudrun.sh", action, target, image], cwd=ROOT, capture_output=True, text=True, timeout=30, env={
            **os.environ, "PATH": f"{tmp_path / 'bin'}:{os.environ['PATH']}", "KEPT": str(tmp_path), "PROJECT_ID": "p", "PROJECT_NUMBER": "1",
            "REGION": "r", "RUNTIME_SA": "app@p", "BUILDER_SA": "builder@p", "GITHUB_ACTIONS": "true", "GITHUB_OUTPUT": str(tmp_path / "output")})
        assert done.returncode == 0, done.stderr
        name = service or TARGETS[target]["service"]
        shutil.move(tmp_path / "last.env", tmp_path / f"{name}.env")
        return done.stdout, (tmp_path / f"{name}.args").read_text().splitlines(), json.loads((tmp_path / f"{name}.env").read_text())
    return run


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
