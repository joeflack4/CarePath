"""UAT's data is a fresh copy of the live data. The copy goes one way, and holds nothing that could lead back to a visitor."""
import asyncio
import json
import os
import uuid
from urllib.parse import urlsplit, urlunsplit

import asyncpg
import pytest

from scripts import copy_to_uat
from scripts.copy_to_uat import COPIED, LEFT_OUT, CopyError, cleaned, copy, place
from service_db_api.db.base import INDEXES
from service_db_api.db.postgres import PostgresStore, _connect_options

VISITOR = "a" * 64


def test_every_collection_of_the_agents_is_decided_about():
    ours = {c for c, _, _ in INDEXES if c.startswith(("agent_", "experiment_", "chat_limit"))}
    assert ours == set(COPIED) | LEFT_OUT


def test_a_field_nobody_decided_about_is_left_out():
    assert cleaned("agent_opinions", {"_id": "1", "id": "2", "typed": "secret words"}, b"k") == {"_id": "1", "id": "2"}


def test_a_visitors_id_becomes_another_one_everywhere():
    item = cleaned("agent_queue", {"visitor": VISITOR, "key": f"{VISITOR}:case:7"}, b"k")
    message = cleaned("agent_inbox", {"visitor": VISITOR, "ref": f"{VISITOR}:lab:1"}, b"k")
    assert VISITOR not in json.dumps([item, message])
    assert item["visitor"] == message["visitor"] and item["key"] == f"{item['visitor']}:case:7"
    assert cleaned("agent_queue", {"visitor": VISITOR}, b"other")["visitor"] != item["visitor"]


def test_neons_two_addresses_are_one_place():
    assert place("postgresql://a:b@ep-x-1-pooler.c-2.aws.neon.tech/db?sslmode=require") == place("postgresql://c:d@ep-x-1.c-2.aws.neon.tech/db")


def test_the_same_database_is_refused():
    with pytest.raises(CopyError, match="same database"):
        asyncio.run(copy("postgresql://a:b@h/db", "postgresql://c:d@h/db"))


@pytest.mark.parametrize("source, target", [("", "postgresql://u:s3cret@127.0.0.1:1/x"), ("postgresql://u:s3cret@127.0.0.1:1/x", "postgresql://u:s3cret@127.0.0.1:1/y")])
def test_a_failure_shows_no_address(monkeypatch, capsys, source, target):
    monkeypatch.setenv("SOURCE_DATABASE_URL", source)
    monkeypatch.setenv("TARGET_DATABASE_URL", target)
    assert copy_to_uat.main() == 1
    shown = "".join(capsys.readouterr())
    assert "keeps its old data" in shown and "s3cret" not in shown and "127.0.0.1" not in shown


# With a real Postgres

@pytest.fixture
def databases():
    """A live database with an owner and a user that can only read, and one for UAT."""
    if "TEST_POSTGRES_URL" not in os.environ:
        pytest.skip("TEST_POSTGRES_URL is not set")
    base, name = urlsplit(os.environ["TEST_POSTGRES_URL"]), uuid.uuid4().hex[:8]
    live, uat, reader = f"live_{name}", f"uat_{name}", f"reader_{name}"

    def url(database, user=None):
        host = f"{user or base.username}{'' if user or not base.password else ':' + base.password}@{base.hostname}:{base.port or 5432}"
        return urlunsplit(base._replace(netloc=host, path=f"/{database}"))

    async def run(database, *statements):
        connection = await asyncpg.connect(**_connect_options(url(database)))
        try:
            for statement in statements:
                await connection.execute(statement)
        finally:
            await connection.close()

    async def fill():
        store = PostgresStore(url(live))
        await store.connect()
        await store.insert("agent_queue", {"id": "1", "visitor": VISITOR, "key": f"{VISITOR}:case:7", "typed": "secret words"})
        await store.insert("experiment_runs", {"id": "run", "state": "finished"})
        await store.insert("chat_limit_salts", {"key": "address", "salt": "s"})
        await store.close()
        old = PostgresStore(url(uat))
        await old.connect()
        await old.insert("agent_cases", {"id": "made in UAT"})
        await old.close()

    asyncio.run(run("postgres", f"CREATE DATABASE {live}", f"CREATE DATABASE {uat}", f"CREATE ROLE {reader} LOGIN"))
    asyncio.run(fill())
    asyncio.run(run(live, f"GRANT SELECT ON agent_records TO {reader}"))
    yield {"owner": url(live), "reader": url(live, reader), "uat": url(uat)}
    asyncio.run(run("postgres", f"DROP DATABASE {live} WITH (FORCE)", f"DROP DATABASE {uat} WITH (FORCE)", f"DROP ROLE {reader}"))


def rows(url):
    async def read():
        connection = await asyncpg.connect(**_connect_options(url))
        try:
            return [(r["collection"], json.loads(r["doc"])) for r in await connection.fetch("SELECT collection, doc FROM agent_records ORDER BY seq")]
        finally:
            await connection.close()
    return asyncio.run(read())


def test_uats_data_is_replaced_and_the_live_data_stays(databases):
    before = rows(databases["owner"])
    counts = asyncio.run(copy(databases["reader"], databases["uat"]))
    assert counts == {"agent_queue": 1, "experiment_runs": 1}
    found = rows(databases["uat"])
    assert [collection for collection, _ in found] == ["agent_queue", "experiment_runs"]
    assert not any(word in json.dumps(found) for word in (VISITOR, "secret words", "made in UAT"))
    assert rows(databases["owner"]) == before
    asyncio.run(copy(databases["reader"], databases["uat"]))  # Again, at the next deploy
    assert len(rows(databases["uat"])) == 2


def test_a_user_who_could_change_the_live_data_is_refused(databases):
    with pytest.raises(CopyError, match="only read"):
        asyncio.run(copy(databases["owner"], databases["uat"]))
    assert rows(databases["uat"])[0][1]["id"] == "made in UAT"


def test_swapped_addresses_change_nothing(databases):
    before = rows(databases["owner"])
    with pytest.raises(CopyError):
        asyncio.run(copy(databases["uat"], databases["owner"]))
    assert rows(databases["owner"]) == before


def test_a_copy_that_breaks_off_leaves_uat_as_it_was(databases, monkeypatch):
    def broken(*_):
        raise ValueError
    monkeypatch.setattr(copy_to_uat, "cleaned", broken)
    with pytest.raises(ValueError):
        asyncio.run(copy(databases["reader"], databases["uat"]))
    assert [doc["id"] for _, doc in rows(databases["uat"])] == ["made in UAT"]


def test_the_owners_script_makes_a_user_that_can_only_read(databases, monkeypatch):
    from scripts import set_secrets
    reader = f"reader_{uuid.uuid4().hex[:8]}"
    monkeypatch.setattr(set_secrets, "READER", reader)
    before = rows(databases["owner"])
    try:
        asyncio.run(set_secrets.read_only(databases["owner"]))
        made = asyncio.run(set_secrets.read_only(databases["owner"]))  # Again: a new password for the same user
        assert urlsplit(made).username == reader and asyncio.run(copy(made, databases["uat"])) == {"agent_queue": 1, "experiment_runs": 1}
        assert rows(databases["owner"]) == before
    finally:
        async def drop():
            connection = await asyncpg.connect(**_connect_options(databases["owner"]))
            await connection.execute(f"DROP OWNED BY {reader}; DROP ROLE {reader}")
            await connection.close()
        asyncio.run(drop())
