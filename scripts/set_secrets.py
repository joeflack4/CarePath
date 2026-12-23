#!/usr/bin/env python3
"""Put a database's address or a token into Google Secret Manager, where Cloud Run reads it. For the account's owner.

  python3 scripts/set_secrets.py neon           # The agents' Postgres (https://console.neon.tech): the pooled connection string
  python3 scripts/set_secrets.py staging-neon   # Staging's own, in a Neon project of its own
  python3 scripts/set_secrets.py uat-neon       # UAT's own, in a Neon project of its own
  python3 scripts/set_secrets.py uat-hf         # UAT's own Hugging Face token, which can only call Inference Providers
  python3 scripts/set_secrets.py mongodb        # The patient record and chats (https://cloud.mongodb.com): the string for drivers
  python scripts/set_secrets.py live-readonly   # For the copy to UAT. Asks for nothing new, see below. Needs the app's Python

Each is taken from the Mac's Keychain (the items are in KINDS) or asked for without showing it. It travels through standard
input, so it never shows in the process list, and it's never printed. See docs/databases.md.

live-readonly takes the live address (as for neon), makes the user carepath_reader there or gives it a new password, lets it
read the agents' table and nothing else, checks that, and saves the address with this user. It changes no data.
"""
import argparse
import asyncio
import getpass
import re
import secrets
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

POSTGRES = r"postgres(ql)?://[^\s<>]+"
APP, WORKFLOW = "carepath-runtime", "demo-deployer"
KINDS = {  # The secret, the Keychain item, what the string looks like, and which accounts may read it
    "neon": ("carepath-agents-database-url", "carepath-neon-url", POSTGRES, (APP,)),
    "staging-neon": ("carepath-staging-database-url", "carepath-staging-neon-url", POSTGRES, (APP,)),
    "uat-neon": ("carepath-uat-database-url", "carepath-uat-neon-url", POSTGRES, (APP, WORKFLOW)),
    "live-readonly": ("carepath-live-readonly-database-url", "carepath-neon-url", POSTGRES, (WORKFLOW,)),
    "uat-hf": ("carepath-uat-hf-api-token", "carepath-uat-hf-api-token", r"hf_[A-Za-z0-9]{20,}", (APP,)),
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


READER = "carepath_reader"


async def read_only(url: str) -> str:
    """The same database's address for a user that can only read the agents' table."""
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    import asyncpg

    from scripts.copy_to_uat import _refuse_writer
    from service_db_api.db.postgres import TABLE, _connect_options

    async def connect(address):
        return await asyncpg.connect(**_connect_options(address), statement_cache_size=0, timeout=30)

    password, parts = secrets.token_hex(24), urlsplit(url)
    owner = await connect(url)
    try:
        async with owner.transaction():
            known = await owner.fetchval("SELECT 1 FROM pg_roles WHERE rolname = $1", READER)
            await owner.execute(f"{'ALTER' if known else 'CREATE'} ROLE {READER} LOGIN PASSWORD '{password}'")
            await owner.execute(f'GRANT SELECT ON public."{TABLE}" TO {READER}')
    finally:
        await owner.close()
    made = urlunsplit(parts._replace(netloc=f"{READER}:{password}@{parts.netloc.rpartition('@')[2]}"))
    reader = await connect(made)
    try:
        await _refuse_writer(reader)
        await reader.fetchval(f'SELECT count(*) FROM public."{TABLE}"')
    finally:
        await reader.close()
    return made


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("kind", choices=list(KINDS))
    parser.add_argument("--project", default="portfolio-demos-517703")
    args = parser.parse_args()
    secret, item, pattern, readers = KINDS[args.kind]
    what = "token" if args.kind.endswith("-hf") else "connection string"
    url = keychain(item) or getpass.getpass(f"Paste CarePath's {args.kind} {what} (it stays hidden): ").strip()
    if not re.fullmatch(pattern, url):
        sys.exit("That isn't complete. A connection string needs its password filled in. Nothing was changed.")
    if args.kind == "live-readonly":
        try:
            url = asyncio.run(read_only(url))
        except Exception as error:  # Its message may quote the address
            sys.exit(f"The read-only user could not be made ({type(error).__name__}). Nothing was saved.")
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
