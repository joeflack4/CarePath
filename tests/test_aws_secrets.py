"""The AWS services' secrets: deploy/aws-secrets.json, the script a person runs, and the one each pod runs. No AWS."""
import json
import os
import subprocess
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread

import pytest

from scripts import aws_secrets
from service_chat.config import Settings as ChatSettings
from service_db_api.config import Settings as DbSettings

ROOT = Path(__file__).parent.parent
LISTED = json.loads(aws_secrets.SECRETS_FILE.read_text())
FETCH = ROOT / "infra" / "terraform" / "modules" / "app" / "fetch_secrets.sh"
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
print(os.environ.get("ANSWER", ""))
"""


@pytest.fixture
def stub(tmp_path):
    program = tmp_path / "aws"
    program.write_text(STUB.format(python=sys.executable))
    program.chmod(0o755)
    calls = tmp_path / "calls"
    env = {"PATH": f"{tmp_path}{os.pathsep}{os.environ['PATH']}", "CALLS": str(calls), "DEPLOY_AWS_REGION": "us-east-1"}
    return env, lambda: [json.loads(line) for line in calls.read_text().splitlines()] if calls.exists() else []


def script(env, *args, stdin=""):
    return subprocess.run([sys.executable, str(ROOT / "scripts" / "aws_secrets.py"), *args], env=env, input=stdin,
                          capture_output=True, text=True, timeout=60)


def test_both_deployments_wait_for_their_pod_identity():
    # The order can't be asserted in "terraform test", so it's read here
    module = ROOT / "infra" / "terraform" / "modules" / "app"
    main = (module / "main.tf").read_text()
    for name in ("db_api", "chat_api"):
        deployment = main.split(f'resource "kubernetes_deployment" "{name}"')[1].split("\nresource ")[0]
        assert "depends_on = [time_sleep.pod_identity, aws_iam_role_policy.read_secrets]" in deployment
    wait = (module / "secrets.tf").read_text().split('resource "time_sleep" "pod_identity"')[1]
    assert "aws_eks_pod_identity_association.service" in wait


def test_every_secret_is_a_setting_of_the_service_that_reads_it():
    for service, cls in (("db-api", DbSettings), ("chat-api", ChatSettings)):
        assert set(LISTED["services"][service]) <= set(cls.model_fields)
        # A path says who reads it: the service's own folder, or the shared one
        assert all(path in (f"{service}/{setting}", f"shared/{setting}") for setting, path in LISTED["services"][service].items())
    assert set(LISTED["generated"]) <= set(aws_secrets.parameters())


def test_terraform_cannot_hold_a_secret_value():
    code = "".join(path.read_text() for path in (ROOT / "infra" / "terraform").rglob("*.tf") if "mongo_atlas" not in path.parts)
    code = "\n".join(line for line in code.splitlines() if not line.strip().startswith("#"))
    for banned in ("kubernetes_secret", '"aws_ssm_parameter', "secretsmanager", '"random_password"', "secret_key_ref",
                   'variable "hf_api_token"', 'variable "mongodb_uri"', 'variable "service_token"'):
        assert banned not in code
    assert "modules/mongo_atlas" not in code, "that module takes a password, which would be in the state"
    assert "TF_VAR_" not in (ROOT / "Makefile").read_text()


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
    done = script({**env, "ANSWER": '{"Version": 1}'}, "put", "SERVICE_TOKEN")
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


def test_check_says_what_is_missing_and_asks_for_no_value(stub):
    env, calls = stub
    there = [{"Name": name, "Type": "SecureString", "Version": 1, "LastModifiedDate": "2026-01-01"}
             for name in aws_secrets.parameters().values()]
    assert script({**env, "ANSWER": json.dumps({"Parameters": there})}, "check").returncode == 0
    done = script({**env, "ANSWER": json.dumps({"Parameters": there[1:]})}, "check")
    assert done.returncode != 0 and "MISSING" in done.stdout
    assert all(call["args"][:2] == ["ssm", "describe-parameters"] and "--with-decryption" not in call["args"] for call in calls())


def test_an_unencrypted_parameter_has_to_be_deleted_first(stub):
    env, _ = stub
    there = [{"Name": name, "Type": "String" if name.endswith("HF_API_TOKEN") else "SecureString", "Version": 1,
              "LastModifiedDate": "2026-01-01"} for name in aws_secrets.parameters().values()]
    done = script({**env, "ANSWER": json.dumps({"Parameters": there})}, "check")
    assert done.returncode != 0 and "NOT ENCRYPTED" in done.stdout and "exposed" in done.stdout
    assert "aws ssm delete-parameter --name /carepath/demo/chat-api/HF_API_TOKEN --region us-east-1" in done.stdout
    # Writing over it is refused by AWS, and the script then says the same
    done = script({**env, "REFUSE": "HierarchyTypeMismatchException"}, "put", "HF_API_TOKEN", stdin=MADE_UP)
    assert done.returncode != 0 and "delete-parameter" in done.stderr and MADE_UP not in done.stdout + done.stderr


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
