"""Every data store must behave the same. MongoDB runs only when TEST_MONGODB_URI is set (as in CI)."""
import asyncio
import os
import uuid

import pytest

from service_db_api.config import settings
from service_db_api.db.memory import MemoryStore


def memory_store():
    return MemoryStore(settings.SYNTHETIC_DATA_DIR, max_chat_logs=3)


def mongo_store():
    from service_db_api.db.mongo import MongoStore

    return MongoStore(os.environ["TEST_MONGODB_URI"], f"test_{uuid.uuid4().hex}", settings.SYNTHETIC_DATA_DIR)


@pytest.mark.parametrize("make_store", [
    memory_store,
    pytest.param(mongo_store, marks=pytest.mark.skipif(
        "TEST_MONGODB_URI" not in os.environ, reason="TEST_MONGODB_URI is not set")),
])
def test_store_contract(make_store):
    async def check():
        store = make_store()
        await store.connect()
        assert (await store.ping())["success"]

        # Loaded with the synthetic data
        patient = await store.find_one("patients", {"mrn": "P000123"})
        assert patient["_id"] == "675000000000000000000001"
        assert await store.find_one("patients", {"mrn": "nope"}) is None

        # Inserting doesn't change the caller's record, and changing a result doesn't change the store
        for n in (1, 3, 2):
            record = {"claim_id": f"C{n}", "patient_mrn": "P1", "service_date": f"2025-01-0{n}"}
            new_id = await store.insert("claims", record)
            assert "_id" not in record
        found = await store.find_one("claims", {"claim_id": "C2"})
        assert found == {**record, "_id": new_id}
        found["claim_id"] = "changed"
        assert await store.find_one("claims", {"claim_id": "C2"})

        async def ids(**options):
            return [c["claim_id"] for c in await store.find("claims", {"patient_mrn": "P1"}, **options)]

        assert await ids() == ["C1", "C3", "C2"]
        assert await ids(sort_desc="service_date") == ["C3", "C2", "C1"]
        assert await ids(skip=1, limit=1) == ["C3"]
        assert await store.count("claims", {"patient_mrn": "P1"}) == 3
        assert await store.count("claims") == 4
        await store.close()

    asyncio.run(check())


def test_memory_store_drops_the_oldest_chat_logs():
    async def check():
        store = memory_store()
        await store.connect()
        for n in range(4):
            await store.insert("chat_logs", {"conversation_id": str(n)})
        assert [log["conversation_id"] for log in await store.find("chat_logs")] == ["1", "2", "3"]

    asyncio.run(check())
