"""Every data store must behave the same. MongoDB runs only when TEST_MONGODB_URI is set (as in CI)."""
import asyncio
import os
import time
import uuid
from datetime import datetime, timezone

import pytest

from features.lab_feed.ingest import MESSAGES, Ingest
from features.lab_feed.synthetic import build_oru
from features.patient_record.record import PatientRecord
from features.patient_record.synthetic import CHILDREN, seed_record
from service_db_api.config import settings
from service_db_api.db.base import DuplicateRecordError
from service_db_api.db.expiring import ExpiringRecords
from service_db_api.db.memory import MemoryStore


def memory_store():
    return MemoryStore(settings.SYNTHETIC_DATA_DIR, max_chat_logs=3)


def mongo_store():
    from service_db_api.db.mongo import MongoStore

    return MongoStore(os.environ["TEST_MONGODB_URI"], f"test_{uuid.uuid4().hex}", settings.SYNTHETIC_DATA_DIR)


async def clean_up(store):
    if store.name == "mongodb":
        await store._client.drop_database(store._db_name)
    await store.close()


every_store = pytest.mark.parametrize("make_store", [
    memory_store,
    pytest.param(mongo_store, marks=pytest.mark.skipif(
        "TEST_MONGODB_URI" not in os.environ, reason="TEST_MONGODB_URI is not set")),
])


@every_store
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

        # Unique fields are enforced
        with pytest.raises(DuplicateRecordError):
            await store.insert("claims", {"claim_id": "C1"})

        # Updating changes the matching record only, and returns it
        updated = await store.update_one("claims", {"claim_id": "C1", "patient_mrn": "P1"}, {"amount": 5})
        assert (updated["claim_id"], updated["amount"], type(updated["_id"])) == ("C1", 5, str)
        updated["amount"] = "changed"
        assert (await store.find_one("claims", {"claim_id": "C1"}))["amount"] == 5
        assert await store.update_one("claims", {"claim_id": "C1", "amount": 4}, {"amount": 6}) is None

        # Deleting returns the record, once
        assert (await store.delete_one("claims", {"claim_id": "C1"}))["amount"] == 5
        assert await store.delete_one("claims", {"claim_id": "C1"}) is None
        assert await store.count("claims") == 3
        await clean_up(store)

    asyncio.run(check())


def test_memory_store_drops_the_oldest_chat_logs():
    async def check():
        store = memory_store()
        await store.connect()
        for n in range(4):
            await store.insert("chat_logs", {"conversation_id": str(n)})
        assert [log["conversation_id"] for log in await store.find("chat_logs")] == ["1", "2", "3"]

    asyncio.run(check())


@every_store
def test_messages_arriving_at_once_stay_correct(make_store):
    """As when several copies of the app share one database: each has its own Ingest and no shared memory."""
    now = datetime.now(timezone.utc)

    def message(control_id, value, status="F"):
        return build_oru(CHILDREN[0], "BMP", control_id, "ORDER1", now, {"2823-3": value}, status=status)

    async def check():
        store = make_store()
        await store.connect()

        async def send_all(*messages):
            return [o.status for o in await asyncio.gather(*(Ingest(PatientRecord(store)).process(m) for m in messages))]

        # The same message, many times at once
        assert sorted(await send_all(*[message("SAME", 4)] * 8)) == ["duplicate"] * 7 + ["processed"]
        # Different first results for one order: one wins and the others are told to send a correction
        assert sorted(await send_all(*(message(f"F{n}", 4) for n in range(5)))) == ["error"] * 5
        # Corrections: every one counts, and none is lost
        assert await send_all(*(message(f"C{n}", 5 + n, "C") for n in range(6))) == ["processed"] * 6
        [result] = await PatientRecord(store).order("ORDER1")
        assert result["version"] == 7 and len(result["previous"]) == 6
        seen = [p["valueQuantity"]["value"] for p in result["previous"]] + [result["resource"]["valueQuantity"]["value"]]
        assert sorted(seen) == [4, 5, 6, 7, 8, 9, 10]
        assert await store.count(MESSAGES) == 19
        assert await store.count("record_locks") == 0
        await clean_up(store)

    asyncio.run(check())


@every_store
def test_only_one_copy_seeds(make_store):
    async def check():
        store = make_store()
        await store.connect()
        ran = []

        async def seed():
            ran.append(1)
            await asyncio.sleep(0.05)

        results = await asyncio.gather(*(PatientRecord(store).seed_once("test", seed) for _ in range(5)))
        assert sorted(results) == [False] * 4 + [True] and len(ran) == 1

        # A seed that was cut short runs again once its claim is old, and repeating the real one adds nothing
        await seed_record(PatientRecord(store))
        count = await store.count("fhir_observations")
        await store.update_one("record_seeds", {"key": "patient-record"}, {"state": "loading", "expires_at": 0})
        await seed_record(PatientRecord(store))
        assert await store.count("fhir_observations") == count > 100
        assert await store.count("encounters", {"patient_mrn": "MRN1001"}) > 5
        await clean_up(store)

    asyncio.run(check())


@every_store
def test_a_lock_left_behind_frees_itself(make_store):
    async def check():
        store = make_store()
        await store.connect()
        await store.insert("record_locks", {"key": "a", "owner": "crashed", "expires_at": time.time() + 0.2})
        with pytest.raises(TimeoutError):
            async with PatientRecord(store).lock(["a"], wait=0.05):
                pass
        async with PatientRecord(store).lock(["a", "b"], wait=2):
            assert await store.count("record_locks") == 2
        assert await store.count("record_locks") == 0
        await clean_up(store)

    asyncio.run(check())


@every_store
def test_secrets_expire_are_capped_and_can_be_taken_once(make_store):
    async def check():
        store = make_store()
        await store.connect()
        codes = ExpiringRecords(store, "smart_codes", ttl=60, limit=2)
        first = await codes.add({"n": 1})
        assert await codes.get(first) == {"n": 1}
        assert first not in str(await store.find("smart_codes"))
        await codes.replace(first, {"n": 2})
        taken = await asyncio.gather(*(codes.take(first) for _ in range(5)))
        assert sorted(taken, key=bool) == [None] * 4 + [{"n": 2}]
        assert await codes.get(await codes.add({}, ttl=-1)) is None
        kept = [await codes.add({"n": n}) for n in range(4)]
        assert [bool(await codes.get(secret)) for secret in kept] == [False, False, True, True]
        await clean_up(store)

    asyncio.run(check())
