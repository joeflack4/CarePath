#!/usr/bin/env python3
"""Set up what CarePath's copy of the agent service (MultiPaaS) needs in Google Cloud, for UAT or the live site. For the owner.

  python scripts/setup_agent_service.py uat --dry-run   # Shows each change, and makes none
  python scripts/setup_agent_service.py uat
  python scripts/setup_agent_service.py cloudrun

Needs the app's Python and gcloud. It makes, if missing: a database and a user of its own beside the app's in the same Neon
project, for the help assistant a user in the app's own database that can use only the schema "help", two keys that the app and the service share, and a Google identity that may read only what it needs. The service uses
the app's own Hugging Face token. Nothing secret is printed or shown in the process list. Running it again changes only what
is missing. See docs/deploy-cloudrun.md.
"""
import argparse
import asyncio
import json
import secrets
import subprocess
import sys
import time
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

PROJECT = "portfolio-demos-517703"
APP, WORKFLOW = "carepath-runtime", "demo-deployer"
NAME = "multipaas"  # The database and its user
HELP_USER, HELP_SCHEMA = "carepath_help", "help"  # In the app's database, for the help assistant's copy of the user guide
TARGETS = json.loads((Path(__file__).resolve().parent.parent / "deploy" / "targets.json").read_text())


def gcloud(*args: str, value: str | None = None, may_fail: bool = False) -> str | None:
    done = subprocess.run(["gcloud", *args, "--project", PROJECT, "--quiet"], input=value, text=True, capture_output=True)
    if done.returncode and not may_fail:
        sys.exit(f"gcloud {' '.join(args[:3])} failed: {done.stderr.strip()[:300]}")
    return None if done.returncode else done.stdout


def account(name: str) -> str:
    return f"{name}@{PROJECT}.iam.gserviceaccount.com"


async def make_database(owner_url: str) -> str:
    """A database and a user of its own in the app's Neon project. Returns the address for the service."""
    import asyncpg

    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    from service_db_api.db.postgres import _connect_options

    password, parts = secrets.token_hex(24), urlsplit(owner_url)
    direct = urlunsplit(parts._replace(netloc=parts.netloc.replace("-pooler.", ".")))  # A database can't be made through the pool
    owner = await asyncpg.connect(**_connect_options(direct), statement_cache_size=0, timeout=30)
    try:
        if await owner.fetchval("SELECT 1 FROM pg_database WHERE datname = $1", NAME):
            raise RuntimeError("the database exists already, but its address isn't saved")
        known = await owner.fetchval("SELECT 1 FROM pg_roles WHERE rolname = $1", NAME)
        await owner.execute(f"{'ALTER' if known else 'CREATE'} ROLE {NAME} LOGIN PASSWORD '{password}'")
        await owner.execute(f"GRANT {NAME} TO CURRENT_USER")
        await owner.execute(f"CREATE DATABASE {NAME} OWNER {NAME}")
        await owner.execute(f"REVOKE CONNECT ON DATABASE {NAME} FROM PUBLIC")
    finally:
        await owner.close()
    made = urlunsplit(parts._replace(netloc=f"{NAME}:{password}@{parts.netloc.rpartition('@')[2]}", path=f"/{NAME}", query="sslmode=require"))
    await check_login(made, "setup_check")
    return made


async def check_login(url: str, table: str) -> None:
    """The new user can sign in, and make a table."""
    import asyncpg

    from service_db_api.db.postgres import _connect_options

    for attempt in range(6):  # Neon's pool may need a moment to know a new user
        try:
            check = await asyncpg.connect(**_connect_options(url), statement_cache_size=0, timeout=30)
            break
        except asyncpg.PostgresError:
            if attempt == 5:
                raise
            await asyncio.sleep(5)
    try:
        await check.execute(f"CREATE TABLE {table} (id int)")
        await check.execute(f"DROP TABLE {table}")
    finally:
        await check.close()


async def make_help_user(owner_url: str) -> str:
    """A user in the app's own database that can use only the schema "help". Returns the address for the service."""
    import asyncpg

    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    from service_db_api.db.postgres import _connect_options

    password, parts = secrets.token_hex(24), urlsplit(owner_url)
    database = parts.path.lstrip("/")
    direct = urlunsplit(parts._replace(netloc=parts.netloc.replace("-pooler.", ".")))
    owner = await asyncpg.connect(**_connect_options(direct), statement_cache_size=0, timeout=30)
    try:
        async with owner.transaction():
            known = await owner.fetchval("SELECT 1 FROM pg_roles WHERE rolname = $1", HELP_USER)
            await owner.execute(f"{'ALTER' if known else 'CREATE'} ROLE {HELP_USER} LOGIN PASSWORD '{password}'")
            await owner.execute(f"GRANT {HELP_USER} TO CURRENT_USER")
            await owner.execute("CREATE EXTENSION IF NOT EXISTS vector")  # Only the owner may
            await owner.execute(f"CREATE SCHEMA IF NOT EXISTS {HELP_SCHEMA} AUTHORIZATION {HELP_USER}")
            await owner.execute(f'GRANT CONNECT ON DATABASE "{database}" TO {HELP_USER}')
            await owner.execute(f"ALTER ROLE {HELP_USER} SET search_path = {HELP_SCHEMA}, public")  # public: for the vector type
    finally:
        await owner.close()
    made = urlunsplit(parts._replace(netloc=f"{HELP_USER}:{password}@{parts.netloc.rpartition('@')[2]}", query="sslmode=require"))
    await check_login(made, f"{HELP_SCHEMA}.setup_check")
    return made


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("target", choices=[name for name, target in TARGETS.items() if "secrets" in target.get("agents", {})])  # Staging's needs nothing
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    app, agents = TARGETS[args.target], TARGETS[args.target]["agents"]
    names = {key: ref.split(":")[0] for key, ref in agents["secrets"].items()}

    def change(what: str, *command: str, **options) -> None:
        print(f"{'Would ' if args.dry_run else ''}{what}")
        if not args.dry_run:
            gcloud(*command, **options)

    def missing(secret: str) -> bool:
        return gcloud("secrets", "describe", secret, may_fail=True) is None

    def save(secret: str, value: str) -> None:
        gcloud("secrets", "create", secret, "--replication-policy=automatic", "--data-file=-", value=value)

    for key, make, what in (("AGENTS_DATABASE_URL", make_database, f"the database {NAME}"),
                            ("AGENTS_HELP_DATABASE_URL", make_help_user, f"the user {HELP_USER} and the schema {HELP_SCHEMA}")):
        if not missing(names[key]):
            continue
        print(f"{'Would make' if args.dry_run else 'Making'} {what}, saved as {names[key]}")
        if not args.dry_run:
            owner_url = gcloud("secrets", "versions", "access", "latest", "--secret", app["secrets"]["AGENTS_DATABASE_URL"].split(":")[0]).strip()
            try:
                url = asyncio.run(make(owner_url))
            except Exception as error:  # Its message may quote the address
                sys.exit(f"{what[0].upper()}{what[1:]} could not be made ({type(error).__name__}). Nothing was saved.")
            save(names[key], url)
    for key in ("AGENTS_APP_KEY", "AGENTS_PASS_KEY"):
        if missing(names[key]):
            print(f"{'Would make' if args.dry_run else 'Making'} {names[key]}")
            if not args.dry_run:
                save(names[key], secrets.token_hex(32))

    identity = account(agents["identity"])
    if gcloud("iam", "service-accounts", "describe", identity, may_fail=True) is None:
        change(f"make the identity {agents['identity']}", "iam", "service-accounts", "create", agents["identity"],
               "--display-name", f"CarePath agent service ({args.target})")
        if not args.dry_run:
            time.sleep(10)
    change(f"let {WORKFLOW} deploy with it", "iam", "service-accounts", "add-iam-policy-binding", identity,
           "--member", f"serviceAccount:{account(WORKFLOW)}", "--role", "roles/iam.serviceAccountUser")
    readers = [(secret, identity) for secret in names.values()]
    readers += [(names[key], account(APP)) for key in ("AGENTS_APP_KEY", "AGENTS_PASS_KEY")]
    for secret, reader in readers:
        change(f"let {reader.split('@')[0]} read {secret}", "secrets", "add-iam-policy-binding", secret,
               "--member", f"serviceAccount:{reader}", "--role", "roles/secretmanager.secretAccessor")
    print("Nothing was changed." if args.dry_run else "Done. The next deploy uses it.")


if __name__ == "__main__":
    main()
