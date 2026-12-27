#!/usr/bin/env python3
"""Check deploy/targets.json, and change what of a deployment runs where.

  python3 scripts/targets.py check
  python3 scripts/targets.py set aws app eks         # as: make runs-on t=aws app=eks
  python3 scripts/targets.py set aws agents cloudrun
  python3 scripts/targets.py on aws                  # as: make target-on t=aws

Each deployment has two independent choices, runs_on.app and runs_on.agents. An unknown key or value is refused.
"""
import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, List

FILE = Path(__file__).resolve().parent.parent / "deploy" / "targets.json"

DEPLOYMENTS = ("aws", "staging", "uat", "cloudrun")
# Where each part may run. A later part, such as data ingestion, gets a line of its own here
CHOICES = {"app": ("cloudrun", "eks"), "agents": ("cloudrun", "aws")}
KEYS = {"enabled", "runs_on", "service", "env", "secrets", "agents", "copy_from", "mongodb"}
AGENT_KEYS = {"enabled", "service", "identity", "env", "secrets"}
MONGODB = ("in_cluster", "external")


def problems(targets: Dict[str, Any]) -> List[str]:
    """What's wrong with the file's content, in plain words. Nothing, if it's fine."""
    found = [f"unknown deployment {name!r}" for name in targets if name not in DEPLOYMENTS]
    for name, target in targets.items():
        if name not in DEPLOYMENTS:
            continue
        found += [f"{name}: unknown key {key!r}" for key in target if key not in KEYS]
        found += [f"{name}.agents: unknown key {key!r}" for key in target.get("agents", {}) if key not in AGENT_KEYS]
        if type(target.get("enabled")) is not bool:
            found.append(f"{name}.enabled is true or false")
        runs_on = target.get("runs_on")
        if not isinstance(runs_on, dict) or set(runs_on) != set(CHOICES):
            found.append(f"{name}.runs_on has exactly these keys: {', '.join(CHOICES)}")
            continue
        found += [f"{name}.runs_on.{part} is {' or '.join(values)}, not {runs_on[part]!r}"
                  for part, values in CHOICES.items() if runs_on[part] not in values]
        if target.get("mongodb", MONGODB[0]) not in MONGODB:
            found.append(f"{name}.mongodb is {' or '.join(MONGODB)}")
        # EKS deployments are made by "make aws-up", which only knows the aws one
        if name != "aws" and runs_on["app"] == "eks":
            found.append(f"{name}.runs_on.app can't be 'eks': only the aws deployment runs on EKS")
        if runs_on["app"] == "cloudrun" and runs_on["agents"] == "aws":
            keys = set(target.get("agents", {}).get("secrets", {}))
            if not {"AGENTS_APP_KEY", "AGENTS_PASS_KEY"} <= keys:
                found.append(f"{name}: with agents on AWS, agents.secrets names AGENTS_APP_KEY and AGENTS_PASS_KEY")
    return found


def load(file: Path = FILE) -> Dict[str, Any]:
    targets = json.loads(file.read_text())
    wrong = problems(targets)
    if wrong:
        sys.exit(f"{file.name} is wrong:\n  " + "\n  ".join(wrong))
    return targets


def save(targets: Dict[str, Any], file: Path = FILE) -> None:
    wrong = problems(targets)
    if wrong:
        sys.exit("Not changed:\n  " + "\n  ".join(wrong))
    file.write_text(json.dumps(targets, indent=2) + "\n")


def show(targets: Dict[str, Any]) -> None:
    for name, target in targets.items():
        runs_on = target["runs_on"]
        print(f"{name:10} {'on ' if target['enabled'] else 'off'}  app: {runs_on['app']:9} agents: {runs_on['agents']}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--file", type=Path, default=FILE, help=argparse.SUPPRESS)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("check")
    commands.add_parser("list")
    change = commands.add_parser("set", help="where a part of a deployment runs")
    change.add_argument("deployment")
    change.add_argument("part")
    change.add_argument("value")
    for switch in ("on", "off"):
        commands.add_parser(switch).add_argument("deployment")
    args = parser.parse_args()
    targets = load(args.file)
    if args.command in ("set", "on", "off"):
        if args.deployment not in targets:
            sys.exit(f"Unknown deployment {args.deployment!r}. There are: {', '.join(targets)}")
        if args.command == "set":
            if args.part not in CHOICES or args.value not in CHOICES[args.part]:
                sys.exit("Usage: set DEPLOYMENT app cloudrun|eks, or set DEPLOYMENT agents cloudrun|aws")
            targets[args.deployment]["runs_on"][args.part] = args.value
        else:
            targets[args.deployment]["enabled"] = args.command == "on"
        save(targets, args.file)
    if args.command != "check":
        show(targets)


if __name__ == "__main__":
    main()
