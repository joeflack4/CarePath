#!/usr/bin/env python3
"""
Replace UAT's database with a fresh copy of the live one. Used by .github/workflows/deploy-copy.yml.

  SOURCE_DATABASE_URL=... TARGET_DATABASE_URL=... python scripts/copy_to_uat.py

One way only: it refuses to start if the source's user could change anything there, and reads in a read-only transaction.
All or nothing: UAT keeps its old data if anything fails. Neither address is ever printed, nor an error that may quote one.

Nothing in that database was typed by a visitor today (cases start from fixed lists). So that it stays true of the copy, only the
fields listed here are copied. A new one is left out until somebody has looked at it: tests/test_copy_to_uat.py fails then.
Browsers' ids are replaced by others, so nobody's cookie from the live site opens anything in UAT.
"""
import asyncio
import hashlib
import hmac
import json
import os
import secrets
import sys
from collections import Counter
from pathlib import Path
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import asyncpg  # noqa: E402

from service_db_api.db.postgres import TABLE, PostgresStore, PostgresStoreError, _connect_options, _describe  # noqa: E402

COPIED = {
    "agent_cases": """agent_version approvals approvals_refused blocked confirmation confirmed cost_usd engine expected false_success fault id loop matches messages
        model model_calls model_failed mrn notes_to_lab nudges order outcome patient_name pending planted_fault queue raw refused_claims
        request right run_id said said_no scenario seconds started_at state steps summary title undone updated_at version visitor waiting_for""",
    "agent_actions": "case key result state",
    "agent_audit": "at case id kind resource visitor",
    "agent_controls": "changed_at paused tools visitor",
    "agent_decisions": "approved at id kind seconds visitor",
    "agent_inbox": "at id mrn read ref text title visitor written_by",
    "agent_opinions": "at cost_usd id jev kind model rules seconds sure",
    "agent_tests": "answers before case_id created_at expected id key planted_fault ran_at request runs scenario title visitor",
    "agent_queue": "case_id check created_at id key kind mrn own patient_name reason resolution review state test title to urgency visitor",
    "experiment_records": "key patient record shown",
    "experiment_runs": """cost_estimated cost_usd experiment finished_at id live measures median_seconds part part_title providers purpose
        real_model revision sessions_done sessions_failed sessions_planned started_at started_by state updated_at versions working_seconds""",
    "experiment_sessions": """claimed_at cost_estimated cost_usd errors expected finished_at id n patient provider question question_id
        record refused results run seconds started_at state tries turns""",
}
COPIED = {collection: frozenset(fields.split()) | {"_id"} for collection, fields in COPIED.items()}
# Known and left out: who asked how much (from visitors' addresses), the secret behind it, and what the live site has spent
LEFT_OUT = frozenset({"chat_limits", "chat_limit_salts", "experiment_days"})

SCHEMA = "public"
SOURCE_TABLE = f'"{SCHEMA}"."{TABLE}"'
SECONDS = 300  # For everything
BATCH = 200


class CopyError(Exception):
    """The message is safe to print."""


def place(url: str) -> tuple:
    """Which database an address leads to. Neon's pooled and direct addresses lead to the same one."""
    parts = urlsplit(url)
    return (parts.hostname or "").replace("-pooler.", ".", 1).lower(), parts.port or 5432, parts.path.strip("/")


def cleaned(collection: str, doc: dict, key: bytes) -> dict:
    """What UAT gets of a record."""
    doc = {field: value for field, value in doc.items() if field in COPIED[collection]}
    visitor = doc.get("visitor")
    if isinstance(visitor, str):
        other = hmac.new(key, visitor.encode(), hashlib.sha256).hexdigest()
        doc["visitor"] = other
        for field in ("key", "ref"):  # These begin with it
            if isinstance(doc.get(field), str) and doc[field].startswith(f"{visitor}:"):
                doc[field] = other + doc[field][len(visitor):]
    return doc


async def _refuse_writer(source) -> None:
    allowed = await source.fetchval(
        "SELECT bool_or(has_table_privilege(current_user, $1, p)) FROM unnest(ARRAY['INSERT', 'UPDATE', 'DELETE', 'TRUNCATE']) p",
        SOURCE_TABLE)
    if allowed is not False:
        raise CopyError("The live database's user may change it. This needs one that can only read")


async def copy(source_url: str, target_url: str) -> Counter:
    if not source_url or not target_url:
        raise CopyError("SOURCE_DATABASE_URL and TARGET_DATABASE_URL are needed")
    if place(source_url) == place(target_url):
        raise CopyError("Both addresses lead to the same database")
    key, counts, skipped = secrets.token_bytes(32), Counter(), Counter()  # The key is forgotten afterwards
    source = target = None
    try:
        source = await asyncpg.connect(**_connect_options(source_url), statement_cache_size=0, timeout=30)
        await _refuse_writer(source)
        store = PostgresStore(target_url, schema=SCHEMA)  # Makes the same table and indexes as the app
        await store.connect()
        await store.close()
        target = await asyncpg.connect(**_connect_options(target_url), statement_cache_size=0, timeout=30)
        async with source.transaction(isolation="repeatable_read", readonly=True), target.transaction():
            await target.execute(f"TRUNCATE {SOURCE_TABLE} RESTART IDENTITY")
            last = 0
            while rows := await source.fetch(
                    f"SELECT seq, collection, doc FROM {SOURCE_TABLE} WHERE seq > $1 ORDER BY seq LIMIT {BATCH}", last):
                last = rows[-1]["seq"]
                kept = []
                for row in rows:
                    if row["collection"] not in COPIED:
                        skipped[row["collection"]] += 1
                        continue
                    doc = cleaned(row["collection"], json.loads(row["doc"]), key)
                    kept.append((row["collection"], json.dumps(doc)))
                    counts[row["collection"]] += 1
                await target.executemany(f"INSERT INTO {SOURCE_TABLE} (collection, doc) VALUES ($1, $2::jsonb)", kept)
    finally:
        for connection in (source, target):
            if connection:
                connection.terminate()
    for collection in sorted(set(skipped) - LEFT_OUT):
        print(f"::warning::{collection} is new and was not copied. Decide about it in scripts/copy_to_uat.py")
    return counts


def main() -> int:
    problem = None
    try:
        counts = asyncio.run(asyncio.wait_for(
            copy(os.environ.get("SOURCE_DATABASE_URL", "").strip(), os.environ.get("TARGET_DATABASE_URL", "").strip()), SECONDS))
    except (CopyError, PostgresStoreError) as error:
        problem = str(error)
    except Exception as error:  # Its message may quote an address
        problem = _describe(error)
    if problem:
        print(f"::error::Nothing was copied, and UAT keeps its old data. {problem}")
        return 1
    print("Copied to UAT: " + (", ".join(f"{n} {name}" for name, n in sorted(counts.items())) or "nothing, because there was nothing"))
    if path := os.environ.get("GITHUB_OUTPUT"):
        with open(path, "a") as output:
            output.write(f"runs={counts['experiment_runs']}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
