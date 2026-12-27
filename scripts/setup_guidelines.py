#!/usr/bin/env python3
"""Set up what the guideline search needs in Google Cloud and Neon, once. For the owner.

  python scripts/setup_guidelines.py cloudrun --dry-run   # Shows each change, and makes none
  python scripts/setup_guidelines.py cloudrun

Needs the app's Python and gcloud. It makes, if missing: a user in the app's own database that can use only the schema "guidelines", the
key that the app and the service share, and a Google identity that may read only those two and the Hugging Face token. Nothing secret is
printed or shown in the process list. Running it again changes only what is missing. Then fill the database: scripts/load_guidelines.py.
"""
import argparse
import asyncio
import secrets
import sys
import time

import setup_agent_service as setup
from setup_agent_service import APP, TARGETS, WORKFLOW, account, gcloud

USER, SCHEMA = "carepath_guidelines", "guidelines"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("target", choices=[name for name, target in TARGETS.items() if "guidelines" in target])
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    guidelines = TARGETS[args.target]["guidelines"]
    url_secret, key_secret, token_secret = (guidelines["secrets"][name].split(":")[0] for name in ("GUIDE_DATABASE_URL", "GUIDE_APP_KEY", "HF_API_TOKEN"))
    owner_secret = TARGETS[args.target]["secrets"]["AGENTS_DATABASE_URL"].split(":")[0]

    def change(what: str, *command: str) -> None:
        print(f"{'Would ' if args.dry_run else ''}{what}")
        if not args.dry_run:
            gcloud(*command)

    def save(secret: str, value: str) -> None:
        gcloud("secrets", "create", secret, "--replication-policy=automatic", "--data-file=-", value=value)

    if gcloud("secrets", "describe", url_secret, may_fail=True) is None:
        print(f"{'Would make' if args.dry_run else 'Making'} the user {USER} and the schema {SCHEMA}, saved as {url_secret}")
        if not args.dry_run:
            owner_url = gcloud("secrets", "versions", "access", "latest", "--secret", owner_secret).strip()
            setup.HELP_USER, setup.HELP_SCHEMA = USER, SCHEMA  # The same kind of user as the help assistant's
            try:
                url = asyncio.run(setup.make_help_user(owner_url))
            except Exception as error:  # Its message may quote the address
                sys.exit(f"The user could not be made ({type(error).__name__}). Nothing was saved.")
            save(url_secret, url)
    if gcloud("secrets", "describe", key_secret, may_fail=True) is None:
        print(f"{'Would make' if args.dry_run else 'Making'} {key_secret}")
        if not args.dry_run:
            save(key_secret, secrets.token_hex(32))

    identity = account(guidelines["identity"])
    if gcloud("iam", "service-accounts", "describe", identity, may_fail=True) is None:
        change(f"make the identity {guidelines['identity']}", "iam", "service-accounts", "create", guidelines["identity"],
               "--display-name", f"CarePath guideline search ({args.target})")
        if not args.dry_run:
            time.sleep(10)
    change(f"let {WORKFLOW} deploy with it", "iam", "service-accounts", "add-iam-policy-binding", identity,
           "--member", f"serviceAccount:{account(WORKFLOW)}", "--role", "roles/iam.serviceAccountUser")
    for secret, reader in ((url_secret, identity), (key_secret, identity), (token_secret, identity), (key_secret, account(APP))):
        change(f"let {reader.split('@')[0]} read {secret}", "secrets", "add-iam-policy-binding", secret,
               "--member", f"serviceAccount:{reader}", "--role", "roles/secretmanager.secretAccessor")
    print("Nothing was changed." if args.dry_run else "Done. Fill the database next, then deploy.")


if __name__ == "__main__":
    main()
