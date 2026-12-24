"""
Put the passages of patients' documents and visit notes into Postgres, for search by meaning (docs/design-search.md).

    VECTOR_DATABASE_URL=postgresql://... python scripts/embed_documents.py              # Every patient
    VECTOR_DATABASE_URL=postgresql://... python scripts/embed_documents.py --mrn P000123

Reads the data store that DATA_STORE names: the synthetic data in memory, or MongoDB. Needs service_chat/requirements-vector.txt.
Run it again whenever documents or notes change: it embeds only what is new or changed, and removes what is gone. Nothing runs it
by itself yet.
"""
import argparse
import asyncio
import os
import sys
from collections import defaultdict
from pathlib import Path
from typing import Dict, List, Optional

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from features.patient_record.record import PatientRecord  # noqa: E402
from features.patient_record.synthetic import seed_record  # noqa: E402
from service_chat.config import settings  # noqa: E402
from service_chat.vector.embedder import LocalEmbedder  # noqa: E402
from service_chat.vector.snippets import Snippet, of_document, of_visit  # noqa: E402
from service_chat.vector.store import Changes, PgVectorSnippets  # noqa: E402
from service_db_api.config import settings as db_settings  # noqa: E402
from service_db_api.db.factory import create_store  # noqa: E402


async def snippets_by_patient(store) -> Dict[str, List[Snippet]]:
    found: Dict[str, List[Snippet]] = defaultdict(list)
    for document in await store.find("documents"):
        found[document["patient_mrn"]] += of_document(document)
    for visit in await store.find("encounters"):
        found[visit["patient_mrn"]] += of_visit(visit)
    return found


async def embed(store, target: PgVectorSnippets, mrn: Optional[str] = None) -> Changes:
    """Make the stored snippets match the data store, for one patient or for all."""
    by_patient = await snippets_by_patient(store)
    await target.setup()
    if mrn:
        patients = [mrn]
    else:
        if not by_patient:  # More likely the wrong store than a clinic without any patient
            raise SystemExit("The data store has no documents or visits, so nothing was changed")
        patients = sorted(set(by_patient) | set(await target.patients()))  # Those who are gone lose their snippets
    changes = [await target.sync(patient, by_patient.get(patient, [])) for patient in patients]
    return Changes(*(sum(column) for column in zip(*changes)))


async def main(mrn: Optional[str]) -> None:
    if not settings.VECTOR_DATABASE_URL:
        raise SystemExit("Set VECTOR_DATABASE_URL to a Postgres database that has the pgvector extension")
    store = create_store(db_settings)
    await store.connect()
    embedder = LocalEmbedder(settings.MODEL_CACHE_DIR)
    embedder.load()
    target = PgVectorSnippets(settings.VECTOR_DATABASE_URL, embedder)
    try:
        if store.name == "memory":  # The made-up children aren't in the files
            await seed_record(PatientRecord(store))
        done = await embed(store, target, mrn)
        print(f"Embedded {done.embedded} passages, kept {done.kept} as they were, removed {done.removed}")
    finally:
        await target.close()
        await store.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--mrn", help="Only this patient")
    os.environ.setdefault("MLLP_PORT", "0")
    asyncio.run(main(parser.parse_args().mrn))
