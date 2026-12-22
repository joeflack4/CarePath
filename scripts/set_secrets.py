#!/usr/bin/env python3
"""Put the agents' database address into Google Secret Manager, where Cloud Run reads it. For the account's owner.

  python3 scripts/set_secrets.py

First make a Neon project just for CarePath (https://console.neon.tech), and copy its pooled connection string. The script
takes it from the Mac's Keychain item `carepath-neon-url`, or asks for it without showing it. It travels through standard
input, so it never shows in the process list, and it's never printed. See docs/deploy-cloudrun.md.
"""
import argparse
import getpass
import re
import subprocess
import sys

SECRET = "carepath-agents-database-url"
KEYCHAIN = "carepath-neon-url"


def keychain() -> str:
    if sys.platform != "darwin":
        return ""
    done = subprocess.run(["security", "find-generic-password", "-s", KEYCHAIN, "-w"], capture_output=True, text=True)
    return done.stdout.strip() if done.returncode == 0 else ""


def gcloud(*args: str, value: str | None = None, may_fail: bool = False) -> bool:
    done = subprocess.run(["gcloud", *args, "--quiet"], input=value, text=True, capture_output=True)
    if done.returncode and not may_fail:
        sys.exit(f"gcloud {' '.join(args[:3])} failed: {done.stderr.strip()[:300]}")
    return done.returncode == 0


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--project", default="portfolio-demos-517703")
    args = parser.parse_args()
    url = keychain() or getpass.getpass("CarePath's Neon connection string (it stays hidden): ").strip()
    if not re.fullmatch(r"postgres(ql)?://\S+", url):
        sys.exit("That doesn't look like a Postgres connection string. Nothing was changed.")
    where = ("--project", args.project)
    if not gcloud("secrets", "describe", SECRET, *where, may_fail=True):
        gcloud("secrets", "create", SECRET, "--replication-policy=automatic", *where)
    gcloud("secrets", "versions", "add", SECRET, "--data-file=-", *where, value=url)
    gcloud("secrets", "add-iam-policy-binding", SECRET, *where, "--role=roles/secretmanager.secretAccessor",
           f"--member=serviceAccount:demo-runtime@{args.project}.iam.gserviceaccount.com")
    print(f"Saved as {SECRET}. The app uses it once deploy/targets.json lists it.")


if __name__ == "__main__":
    main()
