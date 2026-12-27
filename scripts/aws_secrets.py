#!/usr/bin/env python3
"""The AWS services' secrets in SSM Parameter Store. For the account's owner.

  make aws-secret name=HF_API_TOKEN    # Asks for it without showing it. Adds it, or changes it
  make aws-secret name=SERVICE_TOKEN   # Made here at random. Nobody has to choose or see it
  make aws-secrets                     # Makes every generated one that's missing, for what runs on AWS now
  make aws-secrets-check               # Which are there, with their versions and dates. Never their values
  make aws-google-setup                # For the mixed choices: what the Cloud Run side needs in Google. Safe to run again
  make aws-secrets-remove              # Deletes the parameters that are named in the file. Asks first

Which secrets there are, and which service reads which, is in deploy/aws-secrets.json. Which of them are needed follows from
runs_on of the aws deployment in deploy/targets.json. A value reaches the AWS and Google CLIs through standard input, so it's
never in the process list or the shell history, and it's never printed. It can also be piped in:
<command that prints it> | python3 scripts/aws_secrets.py put NAME

The region and profile are DEPLOY_AWS_REGION and DEPLOY_AWS_PROFILE (.env, which make reads).
"""
import argparse
import getpass
import json
import os
import re
import secrets
import subprocess
import sys
from pathlib import Path
from typing import Any, Callable, Dict, List

ROOT = Path(__file__).resolve().parent.parent
SECRETS_FILE = ROOT / "deploy" / "aws-secrets.json"
TARGETS_FILE = ROOT / "deploy" / "targets.json"

# The database in the cluster: its address, as modules/app/main.tf names it
MONGO_URI = "mongodb://carepath:{password}@mongo.carepath-demo.svc.cluster.local:27017/?authSource=admin"


def parameters(file: Path = SECRETS_FILE) -> Dict[str, str]:
    """Each setting that is a secret, and its parameter's name."""
    listed = json.loads(file.read_text())
    return {setting: f"{listed['prefix']}/{path}" for service in listed["services"].values() for setting, path in service.items()}


def generated() -> List[str]:
    """The names of the parameters whose values are made at random."""
    names = parameters()
    return sorted({names[setting] for setting in json.loads(SECRETS_FILE.read_text())["generated"]})


def aws_target() -> Dict[str, Any]:
    return json.loads(TARGETS_FILE.read_text())["aws"]


def hub_on_aws(target: Dict[str, Any]) -> bool:
    """Whether the data hub runs on AWS: switched on, and on EKS."""
    return bool(target.get("ingestion", {}).get("enabled")) and target.get("runs_on", {}).get("ingestion") == "eks"


def needed(target: Dict[str, Any]) -> Dict[str, str]:
    """The settings, and their parameters, that what runs on AWS reads. As envs/demo/main.tf picks them."""
    runs_on = target.get("runs_on", {})
    app, agents = runs_on.get("app") == "eks", runs_on.get("agents") == "aws"
    services = []
    if app:
        services += ["db-api", "chat-api"] + (["mongo"] if target.get("mongodb", "in_cluster") == "in_cluster" else [])
    if agents:
        services += ["agents-api", "agents-worker", "temporal"]
    hub = hub_on_aws(target)
    if hub:
        services += ["hub", "airflow", "ingestion-db-init"]
    hugging_face = app and target.get("env", {}).get("DEFAULT_LLM_MODE", "hosted") != "mock"
    listed = json.loads(SECRETS_FILE.read_text())["services"]
    names = parameters()
    return {setting: names[setting] for service in services for setting in listed[service]
            if (setting != "HF_API_TOKEN" or hugging_face) and (setting != "HUB_APP_KEY" or hub)}


def where() -> List[str]:
    profile = os.environ.get("DEPLOY_AWS_PROFILE")
    return ["--region", os.environ["DEPLOY_AWS_REGION"], *(["--profile", profile] if profile else [])]


def replace_unencrypted(setting: str, name: str) -> str:
    """A parameter's type can't be changed by writing over it, so it has to go first."""
    return (f"  It can't be written over. Delete it, then add it again:\n"
            f"    aws ssm delete-parameter --name {name} {' '.join(where())}\n"
            f"    make aws-secret name={setting}\n"
            f"  Treat the old value as exposed: make a new one, and revoke the old one where it came from.")


def aws(args: List[str], stdin: str | None = None, hint: str = "") -> str:
    done = subprocess.run(["aws", "ssm", *args, *where(), "--output", "json", "--no-cli-pager"], input=stdin, text=True, capture_output=True)
    if done.returncode:
        # Only the error's code: a message from AWS may quote what was sent
        code = re.search(r"An error occurred \((\w+)\)", done.stderr)
        reason = code[1] if code else "are you signed in? See 'make aws-login'"
        more = f"\n{hint}" if hint and reason == "HierarchyTypeMismatchException" else ""
        sys.exit(f"aws ssm {args[0]} failed (exit {done.returncode}): {reason}{more}")
    return done.stdout


def save(setting: str, name: str, value: str) -> int:
    # Standard tier and the account's own key (aws/ssm): neither costs anything
    # "file:///dev/stdin" makes the CLI read the value from the pipe, so it's in no argument
    request = ["put-parameter", "--name", name, "--type", "SecureString", "--tier", "Standard", "--overwrite"]
    return json.loads(aws([*request, "--value", "file:///dev/stdin"], value, replace_unencrypted(setting, name)))["Version"]


def read(name: str) -> str:
    """A value, only to hand it on: to the database's address, or to Google. Never printed."""
    return json.loads(aws(["get-parameter", "--name", name, "--with-decryption"]))["Parameter"]["Value"]


def found(names: List[str]) -> Dict[str, Dict[str, Any]]:
    """The parameters that are there, with their types and dates. describe-parameters never returns a value."""
    entries: Dict[str, Dict[str, Any]] = {}
    for start in range(0, len(names), 10):  # A filter takes 50 values, a short list is plenty
        filters = f"Key=Name,Values={','.join(names[start:start + 10])}"
        entries.update({entry["Name"]: entry for entry in json.loads(aws(["describe-parameters", "--parameter-filters", filters]))["Parameters"]})
    return entries


def put(setting: str) -> None:
    name = parameters().get(setting)
    if not name:
        sys.exit(f"Usage: make aws-secret name=NAME, where NAME is one of {', '.join(parameters())}")
    if name in generated():
        value = secrets.token_hex(32)
    elif sys.stdin.isatty():
        value = getpass.getpass(f"Paste {setting} (it stays hidden): ").strip()
    else:
        value = sys.stdin.read().strip()
    if not value or re.search(r"[\s<>]", value):
        sys.exit("That isn't complete: it's empty, or has a space or a <placeholder> in it. Nothing was changed.")
    print(f"Saved {name}, version {save(setting, name, value)}. A running service takes it when its pods restart.")


def put_all_generated() -> None:
    """Makes each generated secret that what runs on AWS needs and that isn't there. Nothing that is there changes."""
    target = aws_target()
    wanted = needed(target)
    if not wanted:
        print("Nothing of the aws deployment runs on AWS, so no secret is needed.")
        return
    there = found(sorted(set(wanted.values())))
    made = set()
    for setting, name in wanted.items():
        if name in generated() and name not in there and name not in made:
            save(setting, name, secrets.token_hex(32))
            made.add(name)
            print(f"Made {name}")
    # The database in the cluster has its address from its password
    uri, password = parameters()["MONGODB_URI"], parameters()["MONGODB_PASSWORD"]
    if "MONGODB_PASSWORD" in wanted and (password in made or uri not in there):
        save("MONGODB_URI", uri, MONGO_URI.format(password=read(password)))
        print(f"Made {uri}, from the database's password")
    missing = [setting for setting, name in wanted.items() if name not in generated() and name not in there
               and not (setting == "MONGODB_URI" and "MONGODB_PASSWORD" in wanted)]
    if missing:
        print(f"Still to add by hand: {', '.join(f'make aws-secret name={setting}' for setting in missing)}")


def check() -> None:
    wanted = needed(aws_target())
    if not wanted:
        print("Nothing of the aws deployment runs on AWS, so no secret is needed.")
        return
    there = found(sorted(set(wanted.values())))
    wrong, seen = [], set()
    for setting, name in wanted.items():
        if name in seen:
            continue
        seen.add(name)
        entry = there.get(name)
        if not entry:
            wrong.append(setting)
            how = "make aws-secrets" if name in generated() or setting == "MONGODB_URI" else f"make aws-secret name={setting}"
            print(f"MISSING  {name}    add it: {how}")
        elif entry["Type"] != "SecureString":
            wrong.append(setting)
            print(f"NOT ENCRYPTED  {name}  (type {entry['Type']})\n{replace_unencrypted(setting, name)}")
        else:
            print(f"ok       {name}    version {entry['Version']}, changed {entry['LastModifiedDate']}")
    if wrong:
        sys.exit(f"Not ready: {', '.join(wrong)}")


def gcloud(args: List[str], stdin: str | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(["gcloud", *args, "--project", os.environ["PROJECT_ID"], "--quiet"], input=stdin, text=True, capture_output=True)


def google(args: List[str], stdin: str | None = None) -> str:
    done = gcloud(args, stdin)
    if done.returncode:  # Its message could quote what was sent
        sys.exit(f"gcloud {' '.join(args[:3])} failed (exit {done.returncode}). Are you signed in, and may you do this in PROJECT_ID?")
    return done.stdout


def google_secret(secret: str, value: Callable[[], str]) -> None:
    """Makes the secret, or gives it a new version if its value isn't this one."""
    if gcloud(["secrets", "describe", secret]).returncode:
        google(["secrets", "create", secret, "--replication-policy=automatic"])
    now = gcloud(["secrets", "versions", "access", "latest", "--secret", secret])
    new = value()
    if now.returncode or now.stdout != new:
        google(["secrets", "versions", "add", secret, "--data-file=-"], new)
        print(f"Saved a value in {secret}")
    else:
        print(f"{secret} already has this value")


def hugging_face_token(secret: str) -> str:
    """The one value that nothing here can make: asked for only if Google doesn't have it."""
    now = gcloud(["secrets", "versions", "access", "latest", "--secret", secret])
    if not now.returncode:
        return now.stdout
    value = (getpass.getpass("Paste the Hugging Face token (it stays hidden): ") if sys.stdin.isatty() else sys.stdin.read()).strip()
    if not value or re.search(r"[\s<>]", value):
        sys.exit("That isn't complete: it's empty, or has a space or a <placeholder> in it.")
    return value


def google_setup() -> None:
    """What the Cloud Run side of the aws deployment needs in Google: the agent service's account, three secrets, and who
    may read them. Every value reaches gcloud through standard input. Safe to run again."""
    missing = [name for name in ("PROJECT_ID", "RUNTIME_SA") if not os.environ.get(name)]
    if missing:
        sys.exit(f"Set {' and '.join(missing)}, as for scripts/cloudrun.sh (docs/deploy.md)")
    target = aws_target()
    agents = target["agents"]
    keys = {setting: agents["secrets"][setting].split(":")[0] for setting in ("AGENTS_APP_KEY", "AGENTS_PASS_KEY")}
    token = agents["secrets"]["AGENTS_MODEL_API_KEY"].split(":")[0]
    account = f"{agents['identity']}@{os.environ['PROJECT_ID']}.iam.gserviceaccount.com"
    if gcloud(["iam", "service-accounts", "describe", account]).returncode:
        google(["iam", "service-accounts", "create", agents["identity"], "--display-name", "CarePath demo agent service"])
        print(f"Made the service account {agents['identity']}")
    for setting, secret in keys.items():
        google_secret(secret, lambda setting=setting: read(parameters()[setting]))
    google_secret(token, lambda: hugging_face_token(token))
    # The agent service reads all three. So does the app: the keys to call it, and the token for its chat
    for secret in [*keys.values(), token]:
        for member in (account, os.environ["RUNTIME_SA"]):
            google(["secrets", "add-iam-policy-binding", secret, "--member", f"serviceAccount:{member}",
                    "--role", "roles/secretmanager.secretAccessor"])
    print("Ready. Deploy the Cloud Run side with scripts/cloudrun.sh (docs/deploy.md)")


def remove_all(yes: bool) -> None:
    names = sorted(set(parameters().values()))
    there = sorted(found(names))
    if not there:
        print("None of the parameters is there.")
        return
    print("These parameters will be deleted, and can't be brought back:\n  " + "\n  ".join(there))
    if not yes and input("Type 'remove' to delete them: ").strip() != "remove":
        sys.exit("Nothing was deleted.")
    for name in there:
        aws(["delete-parameter", "--name", name])
        print(f"Deleted {name}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("put", help="add or change one secret").add_argument("setting", nargs="?", default="")
    commands.add_parser("put-all-generated", help="make the generated secrets that are missing")
    commands.add_parser("check", help="show which secrets are there")
    commands.add_parser("google-setup", help="make what the Cloud Run side needs in Google")
    commands.add_parser("remove-all", help="delete the parameters in the file").add_argument("--yes", action="store_true")
    args = parser.parse_args()
    if not os.environ.get("DEPLOY_AWS_REGION"):
        sys.exit("Set DEPLOY_AWS_REGION (in .env), the region you deploy to. Parameters belong to a region.")
    if args.command == "put":
        put(args.setting)
    elif args.command == "put-all-generated":
        put_all_generated()
    elif args.command == "check":
        check()
    elif args.command == "google-setup":
        google_setup()
    else:
        remove_all(args.yes)


if __name__ == "__main__":
    main()
