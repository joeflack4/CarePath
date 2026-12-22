#!/usr/bin/env python3
"""Put a database's address into Google Secret Manager, where Cloud Run reads it. For the account's owner.

  python3 scripts/set_secrets.py neon      # The agents' Postgres (https://console.neon.tech): the pooled connection string
  python3 scripts/set_secrets.py uat-neon  # UAT's own Postgres, in a Neon project of its own
  python3 scripts/set_secrets.py live-readonly  # The agents' Postgres again, with a user that can only read. For the copy to UAT
  python3 scripts/set_secrets.py mongodb   # The patient record and chats (https://cloud.mongodb.com): the string for drivers

Make a project just for CarePath first. The script takes the string from the Mac's Keychain, item `carepath-neon-url`,
`carepath-uat-neon-url`, `carepath-live-readonly-neon-url` or `carepath-mongodb-uri`, or asks for it without showing it. It travels through standard input, so it never shows in the
process list, and it's never printed. See docs/databases.md.
"""
import argparse
import getpass
import re
import subprocess
import sys

POSTGRES = r"postgres(ql)?://[^\s<>]+"
APP, WORKFLOW = "demo-runtime", "demo-deployer"
KINDS = {  # The secret, the Keychain item, what the string looks like, and which accounts may read it
    "neon": ("carepath-agents-database-url", "carepath-neon-url", POSTGRES, (APP,)),
    "uat-neon": ("carepath-uat-database-url", "carepath-uat-neon-url", POSTGRES, (APP, WORKFLOW)),
    "live-readonly": ("carepath-live-readonly-database-url", "carepath-live-readonly-neon-url", POSTGRES, (WORKFLOW,)),
    "mongodb": ("carepath-mongodb-uri", "carepath-mongodb-uri", r"mongodb(\+srv)?://[^\s<>]+", (APP,)),
}


def keychain(item: str) -> str:
    if sys.platform != "darwin":
        return ""
    done = subprocess.run(["security", "find-generic-password", "-s", item, "-w"], capture_output=True, text=True)
    return done.stdout.strip() if done.returncode == 0 else ""


def gcloud(*args: str, value: str | None = None, may_fail: bool = False) -> bool:
    done = subprocess.run(["gcloud", *args, "--quiet"], input=value, text=True, capture_output=True)
    if done.returncode and not may_fail:
        sys.exit(f"gcloud {' '.join(args[:3])} failed: {done.stderr.strip()[:300]}")
    return done.returncode == 0


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("kind", choices=list(KINDS))
    parser.add_argument("--project", default="portfolio-demos-517703")
    args = parser.parse_args()
    secret, item, pattern, readers = KINDS[args.kind]
    url = keychain(item) or getpass.getpass(f"CarePath's {args.kind} connection string (it stays hidden): ").strip()
    if not re.fullmatch(pattern, url):
        sys.exit("That isn't a complete connection string. Is the password filled in? Nothing was changed.")
    where = ("--project", args.project)
    if not gcloud("secrets", "describe", secret, *where, may_fail=True):
        gcloud("secrets", "create", secret, "--replication-policy=automatic", *where)
    gcloud("secrets", "versions", "add", secret, "--data-file=-", *where, value=url)
    for account in readers:
        gcloud("secrets", "add-iam-policy-binding", secret, *where, "--role=roles/secretmanager.secretAccessor",
               f"--member=serviceAccount:{account}@{args.project}.iam.gserviceaccount.com")
    print(f"Saved as {secret}. The app uses it once deploy/targets.json lists it.")


if __name__ == "__main__":
    main()
