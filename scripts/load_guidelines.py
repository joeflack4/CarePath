#!/usr/bin/env python
"""
Fill or refresh the guideline search's database from data/guidelines (docs/design-guidelines.md).

Needs GUIDE_DATABASE_URL, unless --dry-run. Only new and changed passages are embedded. It prints counts, never the address.
"""
import argparse
import asyncio
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from service_chat.vector.embedder import LocalEmbedder  # noqa: E402
from service_guidelines import documents  # noqa: E402
from service_guidelines.settings import Settings  # noqa: E402
from service_guidelines.store import Store  # noqa: E402


async def load(found, settings) -> None:
    embedder = LocalEmbedder(settings.MODEL_CACHE_DIR)
    embedder.load()
    store = Store(settings.GUIDE_DATABASE_URL, embedder, settings.GUIDE_SCHEMA, timeout=120)
    try:
        await store.setup()
        changes = await store.sync(found)
    finally:
        await store.close()
    print(f"Embedded {changes.embedded}, kept {changes.kept}, removed {changes.removed} passages.")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[1])
    parser.add_argument("--folder", default=str(ROOT / "data" / "guidelines"))
    parser.add_argument("--dry-run", action="store_true", help="Read the documents and print counts. Touches no database")
    args = parser.parse_args()
    try:
        found = documents.load(args.folder)
        if not found:  # Loading nothing would remove everything
            print(f"No documents in {args.folder}", file=sys.stderr)
            return 1
        print(f"{len(found)} documents, {sum(len(documents.passages(d)) for d in found)} passages, revision {documents.revision(found)}.")
        if args.dry_run:
            return 0
        settings = Settings()
        if not settings.GUIDE_DATABASE_URL:
            print("GUIDE_DATABASE_URL is not set", file=sys.stderr)
            return 1
        asyncio.run(load(found, settings))
    except Exception as error:  # Only the kind: a database's message can quote its address
        print(f"Failed: {type(error).__name__}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
