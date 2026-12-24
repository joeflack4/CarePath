#!/usr/bin/env python3
"""Put the AWS services' secrets into SSM Parameter Store, and check that they're there. For the account's owner.

  make aws-secret name=HF_API_TOKEN    # Asks for it without showing it. Adds it, or changes it
  make aws-secret name=MONGODB_URI
  make aws-secret name=SERVICE_TOKEN   # Made here at random. Nobody has to choose or see it
  make aws-secrets-check               # Which are there, with their versions and dates. Never their values

Which secrets there are, and which service reads which, is in deploy/aws-secrets.json. A value reaches the AWS CLI
through standard input, so it's never in the process list or the shell history, and it's never printed. It can also be
piped in: <command that prints it> | python3 scripts/aws_secrets.py put NAME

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
from typing import Dict, List

SECRETS_FILE = Path(__file__).resolve().parent.parent / "deploy" / "aws-secrets.json"


def parameters(file: Path = SECRETS_FILE) -> Dict[str, str]:
    """Each setting that is a secret, and its parameter's name."""
    listed = json.loads(file.read_text())
    return {setting: f"{listed['prefix']}/{path}" for service in listed["services"].values() for setting, path in service.items()}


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


def put(setting: str) -> None:
    name = parameters().get(setting)
    if not name:
        sys.exit(f"Usage: make aws-secret name=NAME, where NAME is one of {', '.join(parameters())}")
    if setting in json.loads(SECRETS_FILE.read_text())["generated"]:
        value = secrets.token_hex(32)
    elif sys.stdin.isatty():
        value = getpass.getpass(f"Paste {setting} (it stays hidden): ").strip()
    else:
        value = sys.stdin.read().strip()
    if not value or re.search(r"[\s<>]", value):
        sys.exit("That isn't complete: it's empty, or has a space or a <placeholder> in it. Nothing was changed.")
    # Standard tier and the account's own key (aws/ssm): neither costs anything
    # "file:///dev/stdin" makes the CLI read the value from the pipe, so it's in no argument
    request = ["put-parameter", "--name", name, "--type", "SecureString", "--tier", "Standard", "--overwrite"]
    version = json.loads(aws([*request, "--value", "file:///dev/stdin"], value, replace_unencrypted(setting, name)))["Version"]
    print(f"Saved {name}, version {version}. A running service takes it when its pods restart.")


def check() -> None:
    wanted = parameters()
    # describe-parameters returns names and dates, never values
    filters = f"Key=Name,Values={','.join(wanted.values())}"
    found = {entry["Name"]: entry for entry in json.loads(aws(["describe-parameters", "--parameter-filters", filters]))["Parameters"]}
    wrong = []
    for setting, name in wanted.items():
        entry = found.get(name)
        if not entry:
            wrong.append(setting)
            print(f"MISSING  {name}    add it: make aws-secret name={setting}")
        elif entry["Type"] != "SecureString":
            wrong.append(setting)
            print(f"NOT ENCRYPTED  {name}  (type {entry['Type']})\n{replace_unencrypted(setting, name)}")
        else:
            print(f"ok       {name}    version {entry['Version']}, changed {entry['LastModifiedDate']}")
    if wrong:
        sys.exit(f"Not ready: {', '.join(wrong)}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("put", help="add or change one secret").add_argument("setting", nargs="?", default="")
    commands.add_parser("check", help="show which secrets are there")
    args = parser.parse_args()
    if not os.environ.get("DEPLOY_AWS_REGION"):
        sys.exit("Set DEPLOY_AWS_REGION (in .env), the region you deploy to. Parameters belong to a region.")
    if args.command == "put":
        put(args.setting)
    else:
        check()


if __name__ == "__main__":
    main()
