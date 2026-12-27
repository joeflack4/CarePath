#!/usr/bin/env python3
"""Set up what a copy's data hub needs in Google Cloud and Neon, once. For the owner.

  python scripts/setup_hub.py staging --dry-run   # Shows each change, and makes none
  python scripts/setup_hub.py staging
  python scripts/setup_hub.py cloudrun

Needs the app's Python and gcloud. It makes, if missing: a database and a user of its own beside the app's in the same Neon project,
the key that the app and the hub share, and a Google identity that may read only those two. Nothing secret is printed or shown in
the process list. Running it again changes only what is missing. See docs/deploy-cloudrun.md.
"""
import argparse
import asyncio
import secrets
import sys
import time

import setup_agent_service as setup
from setup_agent_service import APP, TARGETS, WORKFLOW, account, gcloud


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("target", choices=[name for name, target in TARGETS.items() if name != "aws" and "ingestion" in target])
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    hub = TARGETS[args.target]["ingestion"]
    url_secret, key_secret = (hub["secrets"][name].split(":")[0] for name in ("HUB_DATABASE_URL", "HUB_APP_KEY"))
    owner_secret = TARGETS[args.target]["secrets"]["AGENTS_DATABASE_URL"].split(":")[0]

    def change(what: str, *command: str, **options) -> None:
        print(f"{'Would ' if args.dry_run else ''}{what}")
        if not args.dry_run:
            gcloud(*command, **options)

    def save(secret: str, value: str) -> None:
        gcloud("secrets", "create", secret, "--replication-policy=automatic", "--data-file=-", value=value)

    if gcloud("secrets", "describe", url_secret, may_fail=True) is None:
        setup.NAME = f"data_hub_{args.target}"  # The database and its user
        print(f"{'Would make' if args.dry_run else 'Making'} the database {setup.NAME}, saved as {url_secret}")
        if not args.dry_run:
            owner_url = gcloud("secrets", "versions", "access", "latest", "--secret", owner_secret).strip()
            try:
                url = asyncio.run(setup.make_database(owner_url))
            except Exception as error:  # Its message may quote the address
                sys.exit(f"The database could not be made ({type(error).__name__}). Nothing was saved.")
            save(url_secret, url.replace("-pooler.", "."))  # Not through the pool: dbt keeps settings for its session
    if gcloud("secrets", "describe", key_secret, may_fail=True) is None:
        print(f"{'Would make' if args.dry_run else 'Making'} {key_secret}")
        if not args.dry_run:
            save(key_secret, secrets.token_hex(32))

    identity = account(hub["identity"])
    if gcloud("iam", "service-accounts", "describe", identity, may_fail=True) is None:
        change(f"make the identity {hub['identity']}", "iam", "service-accounts", "create", hub["identity"],
               "--display-name", f"CarePath data hub ({args.target})")
        if not args.dry_run:
            time.sleep(10)
    change(f"let {WORKFLOW} deploy with it", "iam", "service-accounts", "add-iam-policy-binding", identity,
           "--member", f"serviceAccount:{account(WORKFLOW)}", "--role", "roles/iam.serviceAccountUser")
    for secret, reader in ((url_secret, identity), (key_secret, identity), (key_secret, account(APP))):
        change(f"let {reader.split('@')[0]} read {secret}", "secrets", "add-iam-policy-binding", secret,
               "--member", f"serviceAccount:{reader}", "--role", "roles/secretmanager.secretAccessor")
    print("Nothing was changed." if args.dry_run else "Done. The next deploy uses it.")


if __name__ == "__main__":
    main()
