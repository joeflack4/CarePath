"""The AWS services' secrets: deploy/aws-secrets.json, the script a person runs, and the one each pod runs. No AWS."""
import json
import os
import re
import subprocess
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread

import pytest

from scripts import aws_secrets
from service_chat.config import Settings as ChatSettings
from service_db_api.config import Settings as DbSettings
from features.agents import Settings as AgentSettings
from features.data_hub import Settings as HubPageSettings
from service_hub.settings import Settings as HubSettings
from service_agents.config import Settings as AgentServiceSettings

ROOT = Path(__file__).parent.parent
LISTED = json.loads(aws_secrets.SECRETS_FILE.read_text())
FETCH = ROOT / "infra" / "terraform" / "modules" / "workloads" / "fetch_secrets.sh"
MADE_UP = "made-up-value-for-tests"

# Stands in for the AWS CLI: writes down how it was called, and what it was given
STUB = """#!{python}
import json, os, sys
with open(os.environ["CALLS"], "a") as calls:
    calls.write(json.dumps({{"args": sys.argv[1:], "stdin": sys.stdin.read() if "file:///dev/stdin" in sys.argv else ""}}) + "\\n")
if os.environ.get("REFUSE"):
    sys.exit("An error occurred (" + os.environ["REFUSE"] + ") when calling PutParameter")
if os.environ.get("FAIL"):
    sys.exit("An error occurred (AccessDeniedException): you sent " + os.environ["FAIL"])
if "get-parameter" in sys.argv:
    print(json.dumps({{"Parameter": {{"Value": "{made_up}"}}}}) if "text" not in sys.argv else os.environ.get("ANSWER", ""))
elif "put-parameter" in sys.argv:
    print('{{"Version": 1}}')
else:
    print(os.environ.get("ANSWER", ""))
"""


@pytest.fixture
def stub(tmp_path):
    program = tmp_path / "aws"
    program.write_text(STUB.format(python=sys.executable, made_up=MADE_UP))
    program.chmod(0o755)
    calls = tmp_path / "calls"
    env = {"PATH": f"{tmp_path}{os.pathsep}{os.environ['PATH']}", "CALLS": str(calls), "DEPLOY_AWS_REGION": "us-east-1"}
    return env, lambda: [json.loads(line) for line in calls.read_text().splitlines()] if calls.exists() else []


def script(env, *args, stdin=""):
    return subprocess.run([sys.executable, str(ROOT / "scripts" / "aws_secrets.py"), *args], env=env, input=stdin,
                          capture_output=True, text=True, timeout=60)


def test_the_deployments_wait_for_their_pod_identity():
    # The order can't be asserted in "terraform test", so it's read here
    module = (ROOT / "infra" / "terraform" / "modules" / "workloads" / "main.tf").read_text()
    deployment = module.split('resource "kubernetes_deployment_v1" "workload"')[1]
    assert "depends_on = [time_sleep.pod_identity, aws_iam_role_policy.read_secrets]" in deployment
    wait = module.split('resource "time_sleep" "pod_identity"')[1].split("\nresource ")[0]
    assert "aws_eks_pod_identity_association.workload" in wait


def test_every_secret_is_a_setting_of_the_service_that_reads_it():
    # db-api also runs the features, which have the agent service's address and keys
    settings = {"db-api": [DbSettings, AgentSettings, HubPageSettings], "chat-api": [ChatSettings], "agents-api": [AgentServiceSettings],
                "agents-worker": [AgentServiceSettings]}
    for service, classes in settings.items():
        assert set(LISTED["services"][service]) <= {name for cls in classes for name in cls.model_fields}, service
    # The hub's two containers. The database's password isn't a setting: the pod makes the address from it
    assert set(LISTED["services"]["hub"]) - {"HUB_DB_PASSWORD"} <= set(HubSettings.model_fields)
    start = (ROOT / "service_hub" / "airflow" / "start.py").read_text()
    assert all(f'"{name}"' in start for name in LISTED["services"]["airflow"] if name.startswith("HUB_AIRFLOW_"))
    # A path says who reads it: the service's own folder, or the shared one
    for service, listed in LISTED["services"].items():
        assert all(path.split("/")[0] in (service, "shared") for path in listed.values()), service
    assert set(LISTED["generated"]) <= set(aws_secrets.parameters())


def test_the_app_and_the_agent_service_read_the_same_keys():
    names = aws_secrets.parameters()
    assert names["AGENT_SERVICE_APP_KEY"] == names["AGENTS_APP_KEY"] and names["AGENT_SERVICE_PASS_KEY"] == names["AGENTS_PASS_KEY"]


def target(app, agents, **more):
    return {"runs_on": {"app": app, "agents": agents}, "env": {}, **more}


def test_what_is_needed_follows_what_runs_on_aws():
    both, app, agents = (set(aws_secrets.needed(target(*on))) for on in (("eks", "aws"), ("eks", "cloudrun"), ("cloudrun", "aws")))
    assert not aws_secrets.needed(target("cloudrun", "cloudrun"))
    assert app == {"SERVICE_TOKEN", "MONGODB_URI", "MONGODB_PASSWORD", "HF_API_TOKEN", "AGENT_SERVICE_APP_KEY", "AGENT_SERVICE_PASS_KEY"}
    assert agents == {"AGENTS_APP_KEY", "AGENTS_PASS_KEY", "POSTGRES_PWD"} and both == app | agents
    # A Hugging Face token only where something asks Hugging Face, a database password only for the database in the cluster
    assert "HF_API_TOKEN" not in aws_secrets.needed(target("eks", "aws", env={"DEFAULT_LLM_MODE": "mock"}))
    assert "MONGODB_PASSWORD" not in aws_secrets.needed(target("eks", "aws", mongodb="external"))


@pytest.mark.parametrize("cls, setting", [(DbSettings, "MONGODB_URI"), (DbSettings, "SERVICE_TOKEN"),
                                          (ChatSettings, "HF_API_TOKEN"), (ChatSettings, "SERVICE_TOKEN")])
def test_a_setting_comes_from_its_file(tmp_path, monkeypatch, cls, setting):
    (tmp_path / setting).write_text(MADE_UP + "\n")
    monkeypatch.delenv(setting, raising=False)
    monkeypatch.chdir(tmp_path)  # Away from any .env
    assert getattr(cls(), setting) != MADE_UP
    monkeypatch.setenv("SECRETS_DIR", str(tmp_path))
    assert getattr(cls(), setting) == MADE_UP
    monkeypatch.setenv(setting, "from-the-environment")
    assert getattr(cls(), setting) == "from-the-environment"


def test_the_data_hub_needs_secrets_only_while_it_is_on():
    def hub(app, agents, ingestion, enabled=True):
        return set(aws_secrets.needed({"runs_on": {"app": app, "agents": agents, "ingestion": ingestion}, "env": {},
                                       "ingestion": {"enabled": enabled}}))

    own = {"HUB_APP_KEY", "HUB_DB_PASSWORD", "AIRFLOW_DB_PASSWORD", "INGESTION_DB_PASSWORD",
           "HUB_AIRFLOW_JWT_SECRET", "HUB_AIRFLOW_PASSWORD"}
    assert hub("cloudrun", "cloudrun", "eks") == own and set(aws_secrets.parameters()) >= own
    assert hub("eks", "aws", "eks") == set(aws_secrets.needed(target("eks", "aws"))) | own
    assert hub("eks", "aws", "eks", enabled=False) == set(aws_secrets.needed(target("eks", "aws")))
    assert not hub("cloudrun", "cloudrun", "cloudrun")
    assert {aws_secrets.parameters()[name] for name in own} <= set(aws_secrets.generated())


def test_a_value_reaches_aws_through_standard_input_only(stub):
    env, calls = stub
    done = script({**env, "ANSWER": '{"Version": 3}'}, "put", "HF_API_TOKEN", stdin=MADE_UP + "\n")
    assert done.returncode == 0, done.stderr
    [call] = calls()
    assert MADE_UP not in " ".join(call["args"]) + done.stdout + done.stderr
    assert call["stdin"] == MADE_UP
    assert call["args"][:9] == ["ssm", "put-parameter", "--name", "/carepath/demo/chat-api/HF_API_TOKEN",
                                "--type", "SecureString", "--tier", "Standard", "--overwrite"]


def test_the_service_token_is_made_not_asked_for(stub):
    env, calls = stub
    done = script(env, "put", "SERVICE_TOKEN")
    assert done.returncode == 0, done.stderr
    value = calls()[0]["stdin"]
    assert len(value) == 64 and value not in done.stdout


@pytest.mark.parametrize("args, value", [(("put", "HF_API_TOKEN"), ""), (("put", "MONGODB_URI"), "mongodb://a:<password>@b"),
                                         (("put", "NOT_A_SECRET"), MADE_UP), (("put",), MADE_UP)])
def test_nothing_is_sent_that_is_incomplete_or_unknown(stub, args, value):
    env, calls = stub
    assert script(env, *args, stdin=value).returncode != 0
    assert not calls()


def test_an_error_does_not_quote_the_value(stub):
    env, _ = stub
    done = script({**env, "FAIL": MADE_UP}, "put", "HF_API_TOKEN", stdin=MADE_UP)
    assert done.returncode != 0 and "AccessDeniedException" in done.stderr
    assert MADE_UP not in done.stdout + done.stderr


def everything(**types):
    return [{"Name": name, "Type": types.get(name.rsplit("/")[-1], "SecureString"), "Version": 1, "LastModifiedDate": "2026-01-01"}
            for name in sorted(set(aws_secrets.parameters().values()))]


def test_check_says_what_is_missing_and_asks_for_no_value(stub):
    env, calls = stub
    there = everything()
    assert script({**env, "ANSWER": json.dumps({"Parameters": there})}, "check").returncode == 0
    done = script({**env, "ANSWER": json.dumps({"Parameters": [e for e in there if not e["Name"].endswith("SERVICE_TOKEN")]})}, "check")
    assert done.returncode != 0 and "MISSING" in done.stdout
    assert all(call["args"][:2] == ["ssm", "describe-parameters"] and "--with-decryption" not in call["args"] for call in calls())


def test_an_unencrypted_parameter_has_to_be_deleted_first(stub):
    env, _ = stub
    there = everything(HF_API_TOKEN="String")
    done = script({**env, "ANSWER": json.dumps({"Parameters": there})}, "check")
    assert done.returncode != 0 and "NOT ENCRYPTED" in done.stdout and "exposed" in done.stdout
    assert "aws ssm delete-parameter --name /carepath/demo/chat-api/HF_API_TOKEN --region us-east-1" in done.stdout
    # Writing over it is refused by AWS, and the script then says the same
    done = script({**env, "REFUSE": "HierarchyTypeMismatchException"}, "put", "HF_API_TOKEN", stdin=MADE_UP)
    assert done.returncode != 0 and "delete-parameter" in done.stderr and MADE_UP not in done.stdout + done.stderr


def test_put_all_generated_makes_only_what_is_missing(stub):
    env, calls = stub
    there = [entry for entry in everything() if entry["Name"].endswith(("SERVICE_TOKEN", "HF_API_TOKEN"))]
    done = script({**env, "ANSWER": json.dumps({"Parameters": there})}, "put-all-generated")
    assert done.returncode == 0, done.stderr
    saved = {call["args"][3]: call["stdin"] for call in calls() if call["args"][1] == "put-parameter"}
    names = aws_secrets.parameters()
    assert set(saved) == {names[s] for s in ("AGENTS_APP_KEY", "AGENTS_PASS_KEY", "MONGODB_PASSWORD", "MONGODB_URI", "POSTGRES_PWD")}
    # The database's address is made from its password, and no value is in an argument or printed
    assert saved[names["MONGODB_URI"]] == aws_secrets.MONGO_URI.format(password=MADE_UP)
    said = done.stdout + done.stderr + " ".join(" ".join(call["args"]) for call in calls())
    assert not any(value in said for value in saved.values())


# Stands in for gcloud: keeps the secrets' values, and writes down how it was called
GOOGLE = """#!{python}
import json, os, sys
from pathlib import Path
args, folder = sys.argv[1:], Path(os.environ["CALLS"]).parent / "google"
folder.mkdir(exist_ok=True)
stdin = sys.stdin.read() if "--data-file=-" in args else ""
with open(folder / "calls", "a") as calls:
    calls.write(json.dumps({{"args": args, "stdin": stdin}}) + "\\n")
if args[:2] == ["iam", "service-accounts"]:
    if args[2] == "create": (folder / "account").touch()
    sys.exit(0 if args[2] == "create" or (folder / "account").exists() else 1)
if args[:3] == ["secrets", "versions", "access"]:
    kept = folder / args[args.index("--secret") + 1]
    if not kept.exists() or not kept.read_text(): sys.exit(1)
    print(kept.read_text(), end="")
elif args[:3] == ["secrets", "versions", "add"]: (folder / args[3]).write_text(stdin)
elif args[:2] == ["secrets", "create"]: (folder / args[2]).touch()
elif args[:2] == ["secrets", "describe"]: sys.exit(0 if (folder / args[2]).exists() else 1)
"""


def test_google_is_set_up_once_and_values_go_through_standard_input(stub, tmp_path):
    env, calls = stub
    google = tmp_path / "gcloud"
    google.write_text(GOOGLE.format(python=sys.executable))
    google.chmod(0o755)
    env = {**env, "PROJECT_ID": "p", "RUNTIME_SA": "app@p"}
    said, token = "", "made-up-hugging-face-token"
    for _ in range(2):
        done = script(env, "google-setup", stdin=token + "\n")
        assert done.returncode == 0, done.stderr
        said += done.stdout + done.stderr
    asked = [json.loads(line) for line in (tmp_path / "google" / "calls").read_text().splitlines()]
    added = [call["args"][3] for call in asked if call["args"][:3] == ["secrets", "versions", "add"]]
    # Three secrets, each made and filled once, though it ran twice
    assert added == ["carepath-demo-agents-app-key", "carepath-demo-agents-pass-key", "carepath-demo-hf-api-token"]
    assert len([call for call in asked if call["args"][:3] == ["iam", "service-accounts", "create"]]) == 1
    readers = {(call["args"][2], call["args"][call["args"].index("--member") + 1]) for call in asked if "add-iam-policy-binding" in call["args"]}
    assert readers == {(secret, f"serviceAccount:{who}") for secret in added
                       for who in ("carepath-demo-agents-runtime@p.iam.gserviceaccount.com", "app@p")}
    everything_shown = said + " ".join(" ".join(call["args"]) for call in [*asked, *calls()])
    assert MADE_UP not in everything_shown and token not in everything_shown
    assert (tmp_path / "google" / "carepath-demo-hf-api-token").read_text() == token


def test_remove_all_asks_and_deletes_only_what_is_listed(stub):
    env, calls = stub
    env = {**env, "ANSWER": json.dumps({"Parameters": everything()})}
    assert script(env, "remove-all", stdin="no\n").returncode != 0
    assert not [call for call in calls() if call["args"][1] == "delete-parameter"]
    assert script(env, "remove-all", stdin="remove\n").returncode == 0
    deleted = {call["args"][3] for call in calls() if call["args"][1] == "delete-parameter"}
    assert deleted == set(aws_secrets.parameters().values())


def test_a_pod_writes_each_value_to_a_file_of_its_owner(stub, tmp_path):
    env, calls = stub
    folder = tmp_path / "secrets"
    folder.mkdir()
    env = {**env, "SECRETS_DIR": str(folder), "SSM_PARAMETERS": "A=/p/a B=/p/b", "ANSWER": MADE_UP}
    done = subprocess.run(["/bin/sh", "-c", FETCH.read_text()], env=env, capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr
    assert MADE_UP not in done.stdout + done.stderr
    assert {file.name: (file.read_text().strip(), file.stat().st_mode & 0o777) for file in folder.iterdir()} \
        == {"A": (MADE_UP, 0o600), "B": (MADE_UP, 0o600)}
    assert [call["args"][3] for call in calls()] == ["/p/a", "/p/b"]
    # A parameter that can't be read stops the pod, and the app never starts without it
    failed = subprocess.run(["/bin/sh", "-c", FETCH.read_text()], env={**env, "FAIL": "x"}, capture_output=True, text=True, timeout=60)
    assert failed.returncode != 0 and "/p/a" in failed.stderr


@pytest.mark.skipif(not os.environ.get("AWS_CLI_AGAINST_FAKE"), reason="runs the real AWS CLI against a fake: in CI only")
def test_the_real_aws_cli_understands_both_scripts(tmp_path):
    stored = {}

    class Fake(BaseHTTPRequestHandler):
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            action = self.headers["X-Amz-Target"].split(".")[1]
            if action == "PutParameter" and stored.get(body["Name"], body)["Type"] != body["Type"]:
                return self.reply(400, {"__type": "HierarchyTypeMismatchException", "message": "made up"})
            if action == "PutParameter":
                stored[body["Name"]] = body
                answer = {"Version": 1}
            elif action == "GetParameter":
                assert body["WithDecryption"] is True
                answer = {"Parameter": {"Name": body["Name"], "Value": stored[body["Name"]]["Value"]}}
            else:
                names = body["ParameterFilters"][0]["Values"]
                answer = {"Parameters": [{"Name": n, "Type": stored[n]["Type"], "Version": 1, "LastModifiedDate": 0}
                                         for n in names if n in stored]}
            self.reply(200, answer)

        def reply(self, status, answer):
            data = json.dumps(answer).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/x-amz-json-1.1")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Fake)
    Thread(target=server.serve_forever, daemon=True).start()
    # Nothing of a real account: made-up keys, no config files, and every request goes to the fake
    env = {"PATH": os.environ["PATH"], "HOME": str(tmp_path), "AWS_ENDPOINT_URL": f"http://127.0.0.1:{server.server_port}",
           "AWS_ACCESS_KEY_ID": "made-up", "AWS_SECRET_ACCESS_KEY": "made-up", "AWS_CONFIG_FILE": os.devnull,
           "AWS_SHARED_CREDENTIALS_FILE": os.devnull, "AWS_EC2_METADATA_DISABLED": "true",
           "DEPLOY_AWS_REGION": "us-east-1", "AWS_REGION": "us-east-1"}
    try:
        for setting in aws_secrets.parameters():
            done = script(env, "put", setting, stdin=MADE_UP)
            assert done.returncode == 0, done.stderr
        assert {name: sent["Type"] for name, sent in stored.items()} == {name: "SecureString" for name in aws_secrets.parameters().values()}
        done = script(env, "put-all-generated")
        assert done.returncode == 0, done.stdout + done.stderr
        assert stored[aws_secrets.parameters()["HF_API_TOKEN"]]["Value"] == MADE_UP
        done = script(env, "check")
        assert done.returncode == 0, done.stdout + done.stderr
        name = aws_secrets.parameters()["HF_API_TOKEN"]
        stored[name]["Type"] = "String"
        done = script(env, "check")
        assert done.returncode != 0 and "NOT ENCRYPTED" in done.stdout and "delete-parameter" in done.stdout
        done = script(env, "put", "HF_API_TOKEN", stdin=MADE_UP)
        assert done.returncode != 0 and "HierarchyTypeMismatchException" in done.stderr and "delete-parameter" in done.stderr
        folder = tmp_path / "secrets"
        folder.mkdir()
        done = subprocess.run(["/bin/sh", "-c", FETCH.read_text()], capture_output=True, text=True, timeout=60,
                              env={**env, "SECRETS_DIR": str(folder), "SSM_PARAMETERS": f"HF_API_TOKEN={name}"})
        assert done.returncode == 0, done.stderr
        assert (folder / "HF_API_TOKEN").read_text() == MADE_UP + "\n"
    finally:
        server.shutdown()
