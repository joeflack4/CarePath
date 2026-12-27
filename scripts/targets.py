#!/usr/bin/env python3
"""Check deploy/targets.json, and change what of a deployment runs where.

  python3 scripts/targets.py check
  python3 scripts/targets.py set aws app eks         # as: make runs-on t=aws app=eks
  python3 scripts/targets.py set aws agents cloudrun
  python3 scripts/targets.py set aws ingestion eks   # as: make runs-on t=aws ingestion=eks
  python3 scripts/targets.py on aws                  # as: make target-on t=aws

Each deployment has three choices, runs_on.app, runs_on.agents and runs_on.ingestion. An unknown key or value is refused.
The data hub (ingestion) has a switch of its own, ingestion.enabled. While it's off, its choice does nothing.
So has the guideline search, guidelines.enabled. It runs on Cloud Run only. A deployment without the block doesn't have it.
"""
import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Set, Tuple

FILE = Path(__file__).resolve().parent.parent / "deploy" / "targets.json"

DEPLOYMENTS = ("aws", "staging", "uat", "cloudrun")
# Where each part may run. A later part gets a line of its own here
CHOICES = {"app": ("cloudrun", "eks"), "agents": ("cloudrun", "aws"), "ingestion": ("cloudrun", "eks")}
KEYS = {"enabled", "runs_on", "service", "env", "secrets", "agents", "ingestion", "guidelines", "copy_from", "mongodb"}
AGENT_KEYS = {"enabled", "service", "identity", "env", "secrets"}
INGESTION_KEYS = GUIDELINES_KEYS = AGENT_KEYS
# Named under ingestion.secrets, never written under env
HUB_SECRETS = ("HUB_DATABASE_URL", "HUB_APP_KEY")
GUIDELINES_SECRETS = ("GUIDE_DATABASE_URL", "GUIDE_APP_KEY", "HF_API_TOKEN")
MONGODB = ("in_cluster", "external")


def block_problems(name: str, part: str, block: Any, keys: Set[str], needed: Tuple[str, ...]) -> List[str]:
    """What's wrong with a deployment's "ingestion" or "guidelines" block. `needed` are settings that are secrets."""
    if not isinstance(block, dict):
        return [f"{name}.{part} is a block"]
    found = [f"{name}.{part}: unknown key {key!r}" for key in block if key not in keys]
    if type(block.get("enabled")) is not bool:
        found.append(f"{name}.{part}.enabled is true or false")
    for key in ("service", "identity"):
        if not (isinstance(block.get(key), str) and block[key]):
            found.append(f"{name}.{part}.{key} is a name")
    env, secrets = block.get("env", {}), block.get("secrets", {})
    if not (isinstance(env, dict) and all(isinstance(value, str) for value in env.values())):
        found.append(f"{name}.{part}.env holds text values")
    elif set(env) & set(needed):
        found.append(f"{name}.{part}.env: {' and '.join(needed)} are secrets, named under {part}.secrets")
    if not (isinstance(secrets, dict) and all(isinstance(ref, str) and re.fullmatch(r"[\w-]+:(latest|\d+)", ref) for ref in secrets.values())):
        found.append(f"{name}.{part}.secrets names them, as \"secret-name:version\"")
    return found


def hub_placement_problems(name: str, target: Dict[str, Any]) -> List[str]:
    """Which parts may run where, with the data hub switched on."""
    runs_on, ingestion = target["runs_on"], target.get("ingestion")
    if not (isinstance(ingestion, dict) and ingestion.get("enabled") is True):
        return []
    if runs_on["ingestion"] == "cloudrun":
        if runs_on["app"] == "eks":
            return [f"{name}: the data hub on Cloud Run lets in only the app's Google identity, so with the app on EKS set ingestion to eks"]
        if not set(HUB_SECRETS) <= set(ingestion.get("secrets") or {}):
            return [f"{name}: with the data hub on Cloud Run, ingestion.secrets names {' and '.join(HUB_SECRETS)}"]
    elif runs_on["app"] == "cloudrun" and runs_on["agents"] == "aws":
        return [f"{name}: the data hub on EKS goes with the app on EKS, or alone, with the app and the agents both on Cloud Run"]
    return []


def problems(targets: Dict[str, Any]) -> List[str]:
    """What's wrong with the file's content, in plain words. Nothing, if it's fine."""
    found = [f"unknown deployment {name!r}" for name in targets if name not in DEPLOYMENTS]
    for name, target in targets.items():
        if name not in DEPLOYMENTS:
            continue
        found += [f"{name}: unknown key {key!r}" for key in target if key not in KEYS]
        found += [f"{name}.agents: unknown key {key!r}" for key in target.get("agents", {}) if key not in AGENT_KEYS]
        if "ingestion" in target:
            found += block_problems(name, "ingestion", target["ingestion"], INGESTION_KEYS, HUB_SECRETS)
        if "guidelines" in target:
            guidelines = target["guidelines"]
            found += block_problems(name, "guidelines", guidelines, GUIDELINES_KEYS, GUIDELINES_SECRETS)
            if isinstance(guidelines, dict) and guidelines.get("enabled") is True and not set(GUIDELINES_SECRETS) <= set(guidelines.get("secrets") or {}):
                found.append(f"{name}: with the guideline search on, guidelines.secrets names {', '.join(GUIDELINES_SECRETS)}")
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
        for part in ("app", "ingestion"):
            if name != "aws" and runs_on[part] == "eks":
                found.append(f"{name}.runs_on.{part} can't be 'eks': only the aws deployment runs on EKS")
        found += hub_placement_problems(name, target)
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
        hub = "on" if target.get("ingestion", {}).get("enabled") else "off"
        print(f"{name:10} {'on ' if target['enabled'] else 'off'}  app: {runs_on['app']:9} agents: {runs_on['agents']:9} "
              f"ingestion: {runs_on['ingestion']} ({hub})")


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
                sys.exit("Usage: set DEPLOYMENT app|ingestion cloudrun|eks, or set DEPLOYMENT agents cloudrun|aws")
            targets[args.deployment]["runs_on"][args.part] = args.value
        else:
            targets[args.deployment]["enabled"] = args.command == "on"
        save(targets, args.file)
    if args.command != "check":
        show(targets)


if __name__ == "__main__":
    main()
