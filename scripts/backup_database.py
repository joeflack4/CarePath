#!/usr/bin/env python3
"""
Back up the agents' and experiments' database to a file, and put such a file back. See "Backups" in docs/databases.md.

  SOURCE_DATABASE_URL=... python scripts/backup_database.py save FILE               # Reads only
  TARGET_DATABASE_URL=... python scripts/backup_database.py restore FILE            # Into an empty database
  TARGET_DATABASE_URL=... python scripts/backup_database.py restore FILE --replace  # Throws away what is there

The file is gzipped JSON: a line for each record, and a last line with their number and checksum, so that a file that was cut off is
noticed. Restoring is all or nothing, and compares what the database then holds with that checksum. Addresses are never printed.
"""
import argparse
import asyncio
import gzip
import hashlib
import json
import os
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import asyncpg  # noqa: E402

from scripts.copy_to_uat import SOURCE_TABLE as RECORDS, SCHEMA, CopyError, _refuse_writer  # noqa: E402
from service_db_api.db.postgres import PostgresStore, PostgresStoreError, _connect_options, _describe  # noqa: E402

# Who asked how much, by a hash of the address, and the secret behind the hashes. Together they could lead back to
# an address, so no backup has them. After a restore, every account starts with a fresh count
LEFT_OUT = ["chat_limits", "chat_limit_salts"]
SECONDS = 300
BATCH = 500


class BackupError(Exception):
    """The message is safe to print."""


def _add(digest, collection: str, doc: str) -> None:
    digest.update(json.dumps([collection, doc]).encode())


async def _connect(url: str):
    return await asyncpg.connect(**_connect_options(url), statement_cache_size=0, timeout=30)


async def _read(connection, then) -> str:
    """Hand each record to `then`, oldest first. Returns their checksum. Postgres writes equal documents the same way."""
    digest, last = hashlib.sha256(), 0
    while rows := await connection.fetch(
            f"SELECT seq, collection, doc::text AS doc FROM {RECORDS} WHERE seq > $1 AND collection <> ALL($2::text[]) "
            f"ORDER BY seq LIMIT {BATCH}", last, LEFT_OUT):
        last = rows[-1]["seq"]
        for row in rows:
            _add(digest, row["collection"], row["doc"])
            then(row["collection"], row["doc"])
    return digest.hexdigest()


async def save(url: str, path: Path) -> Counter:
    counts, source = Counter(), await _connect(url)
    try:
        await _refuse_writer(source)
        with gzip.open(path, "wt", encoding="utf-8") as file:
            def write(collection, doc):
                counts[collection] += 1
                file.write(json.dumps([collection, doc]) + "\n")

            async with source.transaction(isolation="repeatable_read", readonly=True):
                checksum = await _read(source, write)
            file.write(json.dumps({"records": counts.total(), "sha256": checksum}) + "\n")
    finally:
        source.terminate()
    if not counts:
        raise BackupError("The database is empty. Is it the right one?")
    return counts


def load(path: Path) -> tuple:
    """The records of a file and their checksum. Fails if anything is missing or changed."""
    try:
        with gzip.open(path, "rt", encoding="utf-8") as file:
            *records, end = map(json.loads, file)
        digest = hashlib.sha256()
        for collection, doc in records:
            _add(digest, collection, doc)
        whole = end == {"records": len(records), "sha256": digest.hexdigest()}
    except (OSError, EOFError, ValueError, TypeError):
        whole = False
    if not whole:
        raise BackupError("This file isn't a whole backup")
    return records, end["sha256"]


async def restore(url: str, path: Path, replace: bool = False) -> Counter:
    records, checksum = load(path)
    store = PostgresStore(url, schema=SCHEMA)  # Makes the same table and indexes as the app
    await store.connect()
    await store.close()
    target = await _connect(url)
    try:
        async with target.transaction():
            await target.execute(f"LOCK TABLE {RECORDS}")
            if replace:
                await target.execute(f"DELETE FROM {RECORDS}")
            elif await target.fetchval(f"SELECT count(*) FROM {RECORDS}"):
                raise BackupError("The database isn't empty. Add --replace to throw away what is there")
            for start in range(0, len(records), BATCH):
                await target.executemany(f"INSERT INTO {RECORDS} (collection, doc) VALUES ($1, $2::jsonb)", records[start:start + BATCH])
            if await _read(target, lambda *_: None) != checksum:
                raise BackupError("What was restored differs from the backup")
    finally:
        target.terminate()
    return Counter(collection for collection, _ in records)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("action", choices=["save", "restore"])
    parser.add_argument("file", type=Path)
    parser.add_argument("--replace", action="store_true")
    args = parser.parse_args()
    name = "SOURCE_DATABASE_URL" if args.action == "save" else "TARGET_DATABASE_URL"
    url = os.environ.get(name, "").strip()
    try:
        if not url:
            raise BackupError(f"{name} is needed")
        work = save(url, args.file) if args.action == "save" else restore(url, args.file, args.replace)
        counts = asyncio.run(asyncio.wait_for(work, SECONDS))
    except (BackupError, CopyError, PostgresStoreError) as error:
        problem = str(error)
    except Exception as error:  # Its message may quote an address
        problem = _describe(error)
    else:
        print(f"{'Saved' if args.action == 'save' else 'Restored'} {counts.total()} records: "
              + ", ".join(f"{n} {collection}" for collection, n in sorted(counts.items())))
        return 0
    print(f"::error::{'No backup was made' if args.action == 'save' else 'Nothing was restored'}. {problem}")
    return 1


if __name__ == "__main__":
    sys.exit(main())
