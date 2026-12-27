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
echo "$*" >> "$KEPT/calls"
if [ "$2 $3" = "services replace" ]; then
  cp "$4" "$KEPT/hub.json"
elif [ "$2 $3" = "services set-iam-policy" ]; then
  cp "$5" "$KEPT/hub.policy"
elif [ "$1 $2" = "builds submit" ]; then
  :
elif [ "$2 $3" = "services list" ]; then
  echo "found"
elif [ "$2" = "deploy" ]; then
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

    def call(action, target, image="", airflow="", cwd=ROOT, **extra):
        return subprocess.run(["bash", "scripts/cloudrun.sh", action, target, image, airflow], cwd=cwd, capture_output=True, text=True, timeout=30, env={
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


@pytest.fixture
def with_hub(tmp_path):
    """A copy of the script and its files with the live site's data hub switched on, or a deployment placed as the test says."""
    def make(target="cloudrun", runs_on=None, enabled=True):
        root = tmp_path / f"hub-{target}-{enabled}-{'-'.join((runs_on or {}).values())}"
        for name in ("scripts/cloudrun.sh", "config.yaml", "deploy/hub-service.jq"):
            (root / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(ROOT / name, root / name)
        changed = json.loads(json.dumps(TARGETS))
        changed[target]["ingestion"]["enabled"] = enabled
        changed["aws"]["enabled"] = True
        changed[target]["runs_on"].update(runs_on or {})
        (root / "deploy" / "targets.json").write_text(json.dumps(changed))
        return root
    return make


HUB = TARGETS["cloudrun"]["ingestion"]
HUB_URL = f"https://{HUB['service']}-1.r.run.app"


def calls(run):
    file = run.folder / "calls"
    return file.read_text().splitlines() if file.exists() else []


@pytest.mark.parametrize("target", ["staging", "uat", "cloudrun"])
def test_with_the_data_hub_off_nothing_of_it_is_deployed(run, with_hub, target):
    off = with_hub(target, enabled=False)
    done = run.call("hub", target, cwd=off)
    assert done.returncode == 0 and "ingestion is off" in done.stdout and not calls(run)
    if target == "staging":  # Its app takes its keys from its agent service
        run("agents", target, "", TARGETS[target]["agents"]["service"], cwd=off)
    _, args, env = run("deploy", target, cwd=off)
    assert "HUB_URL" not in env and "HUB_APP_KEY" not in " ".join(args)


def test_the_data_hub_is_one_instance_that_only_the_app_may_call(run, with_hub):
    done = run.call("hub", "cloudrun", "hub-image", "airflow-image", cwd=with_hub(), GITHUB_OUTPUT=str(run.folder / "hub.out"))
    assert done.returncode == 0, done.stderr
    service = json.loads((run.folder / "hub.json").read_text())
    template = service["spec"]["template"]
    notes, spec = template["metadata"]["annotations"], template["spec"]
    containers = {one["name"]: one for one in spec["containers"]}
    assert service["metadata"]["name"] == HUB["service"] and spec["serviceAccountName"] == f"{HUB['identity']}@p.iam.gserviceaccount.com"
    assert service["metadata"]["annotations"]["run.googleapis.com/invoker-iam-disabled"] == "false"
    assert notes["autoscaling.knative.dev/maxScale"] == "1" and "autoscaling.knative.dev/minScale" not in notes
    assert notes["run.googleapis.com/cpu-throttling"] == "false" and notes["run.googleapis.com/startup-cpu-boost"] == "true"
    assert json.loads(notes["run.googleapis.com/container-dependencies"]) == {"hub": ["kafka"], "airflow": ["postgres", "kafka"]}
    assert set(containers) == {"hub", "kafka", "airflow", "postgres"} and all("startupProbe" in one for one in containers.values())
    assert [name for name, one in containers.items() if "ports" in one] == ["hub"] and containers["hub"]["ports"] == [{"containerPort": 8010}]
    assert (containers["hub"]["image"], containers["airflow"]["image"], containers["airflow"]["args"]) == ("hub-image", "airflow-image", ["all"])
    # Money: 2 vCPU and 4 GiB in all. Ask Joe before raising them
    assert sum(int(one["resources"]["limits"]["cpu"].removesuffix("m")) for one in containers.values()) == 2000
    assert sum(int(one["resources"]["limits"]["memory"].removesuffix("Mi")) for one in containers.values()) == 4096

    env = {name: {e["name"]: e.get("value", e.get("valueFrom")) for e in one["env"]} for name, one in containers.items()}
    assert env["hub"]["HUB_KAFKA_KEEPS"] == "false" and env["hub"]["HUB_MLLP_PORT"] == "0" and env["hub"]["HUB_KAFKA"] == "localhost:9092"
    for name, setting in (("hub", "HUB_DATABASE_URL"), ("hub", "HUB_APP_KEY"), ("airflow", "HUB_DATABASE_URL")):
        secret, version = HUB["secrets"][setting].split(":")
        assert env[name][setting] == {"secretKeyRef": {"name": secret, "key": version}}
    assert "HUB_APP_KEY" not in env["airflow"]
    # Its Airflow has no sign-in, so nobody has a password or key of it to keep
    assert env["airflow"]["AIRFLOW__CORE__SIMPLE_AUTH_MANAGER_ALL_ADMINS"] == "true" and env["airflow"]["HUB_KAFKA"] == "localhost:9092"

    assert json.loads((run.folder / "hub.policy").read_text()) == {"bindings": [{"role": "roles/run.invoker", "members": ["serviceAccount:app@p"]}]}
    assert not any("allUsers" in call or "builds" in call or "no-invoker-iam-check" in call for call in calls(run))
    assert (run.folder / "hub.out").read_text() == "hub_image=hub-image\nairflow_image=airflow-image\n"


def test_without_images_the_data_hubs_are_built_first(run, with_hub):
    done = run.call("hub", "cloudrun", cwd=with_hub(), GITHUB_SHA="abc")
    assert done.returncode == 0, done.stderr
    build = calls(run)[0]
    images = [f"r-docker.pkg.dev/p/cloud-run-source-deploy/{name}:abc" for name in ("carepath-hub", "carepath-hub-airflow")]
    assert build.startswith("builds submit . --config deploy/cloudbuild-hub.yaml") and "serviceAccounts/builder@p" in build
    assert f"_IMAGE={images[0]},_AIRFLOW_IMAGE={images[1]}" in build
    assert run.call("hub", "cloudrun", "only-one", cwd=with_hub()).returncode != 0


def test_the_app_is_told_of_its_data_hub(run, with_hub):
    _, args, env = run("deploy", "cloudrun", cwd=with_hub())
    _, before_args, before = run("deploy", "cloudrun", cwd=with_hub(enabled=False))
    assert env.pop("HUB_URL") == HUB_URL and env == before
    added = f",HUB_APP_KEY={HUB['secrets']['HUB_APP_KEY']}"
    assert after(args, "--set-secrets") == after(before_args, "--set-secrets") + added


def test_off_closes_the_data_hub_too(run, with_hub):
    done = run.call("off", "cloudrun", cwd=with_hub())
    assert done.returncode == 0, done.stderr
    assert any(call.startswith(f"run services update {HUB['service']} ") and "--ingress internal" in call for call in calls(run))


def test_a_data_hub_on_eks_is_none_of_cloud_runs_business(run, with_hub):
    root = with_hub("aws", {"app": "cloudrun", "agents": "cloudrun", "ingestion": "eks"})
    done = run.call("hub", "aws", cwd=root)
    assert done.returncode == 0 and "runs on EKS" in done.stdout and not calls(run)
    _, args, env = run("deploy", "aws", cwd=root)
    assert "HUB_URL" not in env and "HUB_APP_KEY" not in " ".join(args)


def test_an_app_on_eks_cannot_have_a_data_hub_on_cloud_run(run, with_hub):
    done = run.call("hub", "aws", cwd=with_hub("aws", {"app": "eks"}))
    assert done.returncode != 0 and "set runs_on.ingestion" in done.stdout and not calls(run)


GUIDELINES = TARGETS["cloudrun"]["guidelines"]


def test_the_guideline_search_gets_its_own_identity_secrets_and_small_size(run):
    _, args, env = run("guidelines", "cloudrun", "an-image", GUIDELINES["service"])
    assert after(args, "--image") == "an-image" and after(args, "--service-account") == f"{GUIDELINES['identity']}@p.iam.gserviceaccount.com"
    assert (after(args, "--memory"), after(args, "--cpu"), after(args, "--min-instances"), after(args, "--max-instances")) == ("512Mi", "1", "0", "1")
    assert after(args, "--set-secrets") == ",".join(f"{name}={ref}" for name, ref in GUIDELINES["secrets"].items())
    assert env == {**GUIDELINES["env"], "GUIDE_PUBLIC_URL": f"https://{GUIDELINES['service']}-1.r.run.app"}
    # The database of the app and the agents, with everything about patients, isn't among what it gets
    assert TARGETS["cloudrun"]["secrets"]["AGENTS_DATABASE_URL"] not in GUIDELINES["secrets"].values()


def test_the_app_is_told_of_its_guideline_search(run):
    _, args, env = run("deploy", "cloudrun")
    assert env["GUIDE_SERVICE_URL"] == f"https://{GUIDELINES['service']}-1.r.run.app" and "GUIDE_APP_KEY" not in env
    assert f"GUIDE_APP_KEY={GUIDELINES['secrets']['GUIDE_APP_KEY']}" in after(args, "--set-secrets").split(",")


def test_its_image_is_built_first_and_off_closes_it(run):
    run("guidelines", "cloudrun", "", GUIDELINES["service"], GITHUB_SHA="abc")
    build = next(line for line in (run.folder / "calls").read_text().splitlines() if line.startswith("builds submit"))
    assert "deploy/cloudbuild-guidelines.yaml" in build and "carepath-guidelines:abc" in build
    run.call("off", "cloudrun")
    assert f"services update {GUIDELINES['service']}" in (run.folder / "calls").read_text()


def test_switched_off_it_is_closed_and_not_only_forgotten(run, with_hub):
    root = with_hub()
    changed = json.loads((root / "deploy" / "targets.json").read_text())
    changed["cloudrun"]["guidelines"]["enabled"] = False
    (root / "deploy" / "targets.json").write_text(json.dumps(changed))
    for action in ("guidelines", "off"):
        (run.folder / "calls").unlink(missing_ok=True)
        assert run.call(action, "cloudrun", cwd=root).returncode == 0
        closed = [line for line in (run.folder / "calls").read_text().splitlines() if f"services update {GUIDELINES['service']}" in line]
        assert len(closed) == 1 and "--ingress internal" in closed[0]
    assert "GUIDE_SERVICE_URL" not in run("deploy", "cloudrun", cwd=root)[2]


def test_a_target_without_it_deploys_none(run):
    done = run.call("guidelines", "staging")
    assert done.returncode == 0 and "no guideline search" in done.stdout and not list(run.folder.glob("*.args"))
    assert "GUIDE_SERVICE_URL" not in run("deploy", "uat")[2]
