"""
Every data store must behave the same. MongoDB runs only when TEST_MONGODB_URI is set, and Postgres only when
TEST_POSTGRES_URL is set (both as in CI).
"""
import asyncio
import logging
import os
import ssl
import time
import traceback
import uuid
from datetime import datetime, timezone
from urllib.parse import urlsplit, urlunsplit

import pytest

from features.lab_feed.ingest import MESSAGES, Ingest
from features.lab_feed.synthetic import build_oru
from features.patient_record.record import PatientRecord
from features.patient_record.synthetic import CHILDREN, seed_record
from service_db_api.config import settings
from service_db_api.db.base import DuplicateRecordError
from service_db_api.db.expiring import ExpiringRecords
from service_db_api.db.fallback import StoreOrMemory
from service_db_api.db.memory import MemoryStore


def memory_store():
    return MemoryStore(settings.SYNTHETIC_DATA_DIR, max_chat_logs=3)


def mongo_store(**options):
    from service_db_api.db.mongo import MongoStore

    return MongoStore(os.environ["TEST_MONGODB_URI"], f"test_{uuid.uuid4().hex}", settings.SYNTHETIC_DATA_DIR, **options)


POSTGRES_SCHEMAS = []  # Made by the test that is running


def postgres_schema():
    POSTGRES_SCHEMAS.append(f"test_{uuid.uuid4().hex}")
    return POSTGRES_SCHEMAS[-1]


def postgres_store(schema=None):
    from service_db_api.db.postgres import PostgresStore

    return PostgresStore(os.environ["TEST_POSTGRES_URL"], schema=schema or postgres_schema())


@pytest.fixture(autouse=True)
def remove_postgres_schemas():
    """After each test, whether or not it passed."""
    yield

    async def remove():
        import asyncpg

        connection = await asyncpg.connect(os.environ["TEST_POSTGRES_URL"])
        for schema in POSTGRES_SCHEMAS:
            await connection.execute(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE')
        await connection.close()

    if POSTGRES_SCHEMAS:
        asyncio.run(remove())
        POSTGRES_SCHEMAS.clear()


async def clean_up(store):
    if store.name == "mongodb":
        await store._client.drop_database(store._db_name)
    await store.close()


needs_postgres = pytest.mark.skipif("TEST_POSTGRES_URL" not in os.environ, reason="TEST_POSTGRES_URL is not set")
with_mongo = pytest.param(mongo_store, marks=pytest.mark.skipif(
    "TEST_MONGODB_URI" not in os.environ, reason="TEST_MONGODB_URI is not set"))
with_postgres = pytest.param(postgres_store, marks=needs_postgres)

every_store = pytest.mark.parametrize("make_store", [memory_store, with_mongo, with_postgres])
# Postgres is for the agents' own records, so it doesn't load the synthetic data
seeded_store = pytest.mark.parametrize("make_store", [memory_store, with_mongo])


@seeded_store
def test_store_starts_with_the_synthetic_data(make_store):
    async def check():
        store = make_store()
        await store.connect()
        patient = await store.find_one("patients", {"mrn": "P000123"})
        assert patient["_id"] == "675000000000000000000001"
        assert await store.count("claims") == 1
        await clean_up(store)

    asyncio.run(check())


@every_store
def test_store_contract(make_store):
    async def check():
        store = make_store()
        await store.connect()
        assert (await store.ping())["success"]

        assert await store.find_one("patients", {"mrn": "nope"}) is None
        loaded = await store.count("claims")  # Synthetic ones, in the stores that load them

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
        assert await store.count("claims") == loaded + 3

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
        assert await store.count("claims") == loaded + 2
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
        await codes.put(first, {"n": 2})
        taken = await asyncio.gather(*(codes.take(first) for _ in range(5)))
        assert sorted(taken, key=bool) == [None] * 4 + [{"n": 2}]
        assert await codes.get(await codes.add({}, ttl=-1)) is None
        kept = [await codes.add({"n": n}) for n in range(4)]
        assert [bool(await codes.get(secret)) for secret in kept] == [False, False, True, True]
        await clean_up(store)

    asyncio.run(check())


@every_store
def test_only_one_of_many_callers_changes_a_record(make_store):
    async def check():
        store = make_store()
        await store.connect()

        async def together(make):
            return await asyncio.gather(*(make(n) for n in range(12)), return_exceptions=True)

        results = await together(lambda n: store.insert("record_locks", {"key": "a", "owner": n}))
        assert sorted(type(r).__name__ for r in results) == ["DuplicateRecordError"] * 11 + ["str"]

        await store.update_one("record_locks", {"key": "a"}, {"version": 1})
        results = await together(
            lambda n: store.update_one("record_locks", {"key": "a", "version": 1}, {"version": 2, "owner": n}))
        [won] = [r for r in results if r]
        assert await store.find_one("record_locks", {"key": "a"}) == won

        # Callers after the same kind of record each get a different one
        for n in range(8):
            await store.insert("jobs", {"n": n, "state": "new"})
        results = await together(lambda n: store.update_one("jobs", {"state": "new"}, {"state": "taken"}))
        assert sorted(r["n"] for r in results if r) == list(range(8))
        results = await together(lambda n: store.delete_one("jobs", {"state": "taken"}))
        assert sorted(r["n"] for r in results if r) == list(range(8))
        assert await store.count("jobs") == 0
        await clean_up(store)

    asyncio.run(check())


# MongoDB differs in small ways here, such as the order of records that sort the same
@pytest.mark.parametrize("make_store", [memory_store, with_postgres])
def test_filters_and_sorting(make_store):
    async def check():
        store = make_store()
        await store.connect()
        records = [
            {"k": "a", "n": 2, "s": "b", "flag": True, "tags": ["x"]},
            {"k": "b", "n": 10, "s": "B", "flag": False},
            {"k": "c", "n": 2.5, "s": "", "flag": None},
            {"k": "d", "s": None},
            {"k": "e", "n": -1, "s": "a' OR 1=1 --"},
            {"k": "f", "n": 3, "s": "\u00e9"},
        ]
        for record in records:
            await store.insert("things", record)

        async def keys(filters=None, **options):
            return "".join(r["k"] for r in await store.find("things", filters, **options))

        assert await keys() == "abcdef"
        assert await keys({"s": "a' OR 1=1 --"}) == "e"
        assert await keys({"n": 2}) == await keys({"n": 2.0}) == "a"
        assert await keys({"n": "2"}) == ""
        assert await keys({"flag": True}) == "a" and await keys({"flag": False}) == "b"
        assert await keys({"flag": None}) == "cdef"  # Missing counts as null
        assert await keys({"tags": ["x"]}) == "a"
        assert await keys({"s": "b", "n": 2}) == "a"
        # By code point, with missing, null and "" last, in the order they were added
        assert await keys(sort_desc="s") == "faebcd"
        assert await keys({"n": 2}, sort_desc="s") == "a"
        assert await keys(sort_desc="nothing") == "abcdef"
        assert await keys(sort_desc="s", skip=1, limit=2) == "ae"
        assert await keys(skip=4) == "ef"
        assert await keys(skip=9, limit=1) == ""
        await store.delete_one("things", {"k": "d"})
        await store.delete_one("things", {"k": "c"})
        assert await keys(sort_desc="n") == "bfae"  # Numbers by value, not as text

        # What comes back is a copy, with the same types
        [first] = await store.find("things", {"k": "a"})
        first["tags"].append("y")
        changes = {"nested": {"list": [1, 1.5, None, True]}}
        updated = await store.update_one("things", {"_id": first["_id"]}, changes)
        changes["nested"]["list"].append(2)
        assert updated == {**records[0], "_id": first["_id"], "nested": {"list": [1, 1.5, None, True]}}
        assert await keys() == "abef"  # An updated record keeps its place
        await clean_up(store)

    asyncio.run(check())


@needs_postgres
def test_postgres_keeps_records_and_copies_can_start_together():
    async def check():
        schema = postgres_schema()
        stores = [postgres_store(schema) for _ in range(5)]
        await asyncio.gather(*(store.connect() for store in stores))
        await stores[0].insert("claims", {"claim_id": "C1"})
        for store in stores[1:]:
            await store.close()
        await stores[0].close()

        store = postgres_store(schema)
        await store.connect()
        assert await store.count("claims") == 1
        with pytest.raises(DuplicateRecordError, match="claims.claim_id 'C1' is already taken"):
            await store.insert("claims", {"claim_id": "C1"})
        await store.insert("claims", {"claim_id": "C2"})
        with pytest.raises(DuplicateRecordError):
            await store.update_one("claims", {"claim_id": "C2"}, {"claim_id": "C1"})
        await clean_up(store)

    asyncio.run(check())


@needs_postgres
def test_postgres_replaces_dropped_connections():
    """A server, or a Neon database going to sleep, drops connections that the app still thinks are open."""
    from service_db_api.db.postgres import PostgresStore

    target = urlsplit(os.environ["TEST_POSTGRES_URL"])

    async def check():
        connections = []  # One for each connection through here. Setting an event marks it as dropped

        async def forward(reader, writer, dropped, other):
            while (data := await reader.read(65536)) and not dropped.is_set():
                writer.write(data)
            writer.close()
            other.close()  # Not noticed until the app next sends something

        async def relay(client_reader, client_writer):
            server_reader, server_writer = await asyncio.open_connection(target.hostname, target.port or 5432)
            dropped = asyncio.Event()
            connections.append(dropped)
            await asyncio.gather(forward(client_reader, server_writer, dropped, client_writer),
                                 forward(server_reader, client_writer, dropped, server_writer))

        proxy = await asyncio.start_server(relay, "127.0.0.1", 0)
        login = target.netloc.rpartition("@")[0]
        address = f"{login}@127.0.0.1:{proxy.sockets[0].getsockname()[1]}"
        store = PostgresStore(urlunsplit(target._replace(netloc=address)), schema=postgres_schema())
        await store.connect()

        async def drop_them_all():
            await asyncio.gather(*(store.count("things") for _ in range(3)))  # Fill the pool
            for dropped in connections:
                dropped.set()

        await drop_them_all()
        assert await store.insert("things", {"n": 1})
        await drop_them_all()
        assert await store.count("things") == 1
        assert len(connections) > 3
        await clean_up(store)
        proxy.close()

    asyncio.run(check())


@pytest.mark.parametrize("url", [
    "postgresql://owner:s3cret-password@127.0.0.1:1/carepath",  # Nothing listens there
    "postgresql://owner:s3cret-password@db.invalid/carepath?sslmode=require&channel_binding=require",
    "postgresql://owner:s3cret-password@127.0.0.1:s3cret-password/carepath",
    "postgresql://owner:s3cret/password@127.0.0.1/carepath",  # A password that should have been escaped
    "s3cret-password",
])
def test_postgres_never_shows_the_connection_string(url, caplog):
    from service_db_api.db.postgres import PostgresStore, PostgresStoreError

    caplog.set_level(logging.DEBUG)

    async def check():
        store = PostgresStore(url)
        with pytest.raises(PostgresStoreError) as caught:
            await store.connect()
        assert caught.value.__context__ is None and caught.value.__cause__ is None
        assert not (await store.ping())["success"]
        shown = "".join([
            repr(store), str(store), str(await store.ping()), repr(caught.value),
            "".join(traceback.format_exception(caught.type, caught.value, caught.tb)), caplog.text,
        ])
        for secret in ("s3cret", "owner:", "db.invalid"):
            # The traceback quotes this file's own lines, but never the URL
            assert secret not in shown

    asyncio.run(check())


def test_postgres_connection_options():
    from service_db_api.db.postgres import _connect_options

    neon = _connect_options("postgresql://u:p@ep-x-pooler.aws.neon.tech/db?sslmode=require&channel_binding=require")
    assert neon["dsn"] == "postgresql://u:p@ep-x-pooler.aws.neon.tech/db?sslmode=require"
    assert neon["ssl"].verify_mode == ssl.CERT_REQUIRED and neon["ssl"].check_hostname
    assert "ssl" in _connect_options("postgresql://u:p@db.example.com/db")
    assert "ssl" not in _connect_options("postgresql://u:p@db.example.com/db?sslmode=disable")
    assert "ssl" not in _connect_options("postgresql://u:p@localhost:5432/db")


@pytest.mark.parametrize("name", ["", "a b", 'a"b', "a'b", "a.b", "$where", "1a", "a" * 64, "a\n"])
def test_postgres_refuses_odd_names(name):
    from service_db_api.db.postgres import PostgresStore

    async def check():
        store = PostgresStore("postgresql://localhost/db")  # Names are checked before anything connects
        for call in (store.find(name), store.find("a", {name: 1}), store.find("a", sort_desc=name or "a b"),
                     store.insert(name, {})):
            with pytest.raises(ValueError):
                await call
        for options in ({"schema": name}, {"unique": [(name, "a")]}, {"unique": [("a", name)]}):
            with pytest.raises(ValueError):
                PostgresStore("postgresql://localhost/db", **options)

    asyncio.run(check())


# What a live database needs

def test_big_fields_can_be_left_out():
    async def check():
        store = memory_store()
        await store.insert("notes", {"id": "a", "raw": "long", "n": 1})
        assert [sorted(r) for r in await store.find("notes", leave_out=("raw",))] == [["_id", "id", "n"]]
        assert (await store.find("notes"))[0]["raw"] == "long"
    asyncio.run(check())


@pytest.mark.parametrize("make_store", [
    pytest.param(mongo_store, marks=pytest.mark.skipif("TEST_MONGODB_URI" not in os.environ, reason="TEST_MONGODB_URI is not set")),
    pytest.param(postgres_store, marks=pytest.mark.skipif("TEST_POSTGRES_URL" not in os.environ, reason="TEST_POSTGRES_URL is not set")),
])
def test_databases_leave_big_fields_out_too(make_store):
    async def check():
        store = make_store()
        await store.connect()
        try:
            await store.insert("hl7_messages", {"message_key": "a", "raw": "long", "n": 1})
            assert [sorted(r) for r in await store.find("hl7_messages", {"n": 1}, sort_desc="n", limit=5, leave_out=("raw",))] \
                == [["_id", "message_key", "n"]]
        finally:
            await clean_up(store)
    asyncio.run(check())


class Unreachable(MemoryStore):
    name = "mongodb"

    async def connect(self):
        raise ConnectionError("mongodb+srv://user:hidden-word@somewhere")


class Silent(MemoryStore):
    name = "mongodb"

    async def ping(self):
        return {"success": False, "error": "x", "latency_ms": 0}


@pytest.mark.parametrize("database, used", [(Unreachable, "memory"), (Silent, "memory"), (MemoryStore, "database")])
def test_memory_stands_in_for_a_database_that_is_not_there(database, used, caplog):
    async def check():
        broken, memory = database(settings.SYNTHETIC_DATA_DIR), memory_store()
        store = StoreOrMemory(broken, memory)
        await store.connect()
        await store.insert("notes", {"id": "a"})
        assert await (memory if used == "memory" else broken).count("notes") == 1
        await store.close()
    asyncio.run(check())
    assert "hidden-word" not in caplog.text and ("can't be used" in caplog.text) == (used == "memory")


needs_mongo = pytest.mark.skipif("TEST_MONGODB_URI" not in os.environ, reason="TEST_MONGODB_URI is not set")


@needs_mongo
def test_mongodb_deletes_what_has_expired():
    async def check():
        store = mongo_store(chat_log_days=7)
        await store.connect()
        try:
            await store.insert("chat_logs", {"conversation_id": "a", "started_at": "2026-12-21T00:00:00Z"})
            assert "_expires" not in await store.find_one("chat_logs", {"conversation_id": "a"})
            raw = await store._db.chat_logs.find_one({"conversation_id": "a"})
            days = (raw["_expires"].replace(tzinfo=timezone.utc) - datetime.now(timezone.utc)).total_seconds() / 86400
            assert 6.9 < days <= 7
            sessions = ExpiringRecords(store, "sessions", 60)
            await sessions.put("s", {"role": "admin"})
            first = (await store._db.sessions.find_one({}))["_expires"]
            await sessions.put("s", {"role": "admin"}, ttl=3600)  # A longer life moves the date
            assert (await store._db.sessions.find_one({}))["_expires"] > first
            for collection in ("chat_logs", "sessions"):
                indexes = await store._db[collection].index_information()
                assert indexes["_expires_1"]["expireAfterSeconds"] == 0
        finally:
            await clean_up(store)
    asyncio.run(check())


@needs_mongo
def test_old_synthetic_data_is_loaded_again_and_chats_stay():
    async def check():
        store = mongo_store(refresh_days=7)
        await store.connect()
        try:
            record = PatientRecord(store)
            await seed_record(record)
            await store.insert("chat_logs", {"conversation_id": "mine"})
            await store.insert("fhir_patients", {"id": "VISITOR"})
            await store.connect()  # Fresh, so nothing happens
            assert await store.find_one("fhir_patients", {"id": "VISITOR"})
            await store.update_one("record_seeds", {"key": "patient-record"}, {"done_at": "2026-01-01T00:00:00+00:00"})
            await store.connect()
            assert not await store.find_one("fhir_patients", {"id": "VISITOR"})
            assert await store.find_one("patients", {"mrn": "P000123"}) and await store.find_one("chat_logs", {"conversation_id": "mine"})
            await seed_record(record)  # As a feature does at every start
            assert await store.find_one("fhir_patients", {"id": "MRN1001"})
        finally:
            await clean_up(store)

    asyncio.run(check())
