"""Postgres data store, for records that must survive a restart (see docs/design-agents.md, "Storage").

Every collection shares one table of JSONB documents. It behaves like MemoryStore, but starts empty: the synthetic
data isn't loaded into it. Works with Neon, including its pooled address. The connection string is a secret, so
errors name only what kind of thing went wrong, never a message that might quote the address or password.
"""
import asyncio
import hashlib
import json
import re
import ssl
import time
import uuid
from contextlib import suppress
from typing import Any, Awaitable, Callable, Dict, Iterable, List, Optional, Sequence, Tuple
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import asyncpg

from service_db_api.db.base import INDEXES, DuplicateRecordError, Record

UNIQUE: Tuple[Tuple[str, str], ...] = tuple((c, f) for c, f, unique in INDEXES if unique)
INDEXED = frozenset((c, f) for c, f, _ in INDEXES)

TABLE = "agent_records"
NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,62}")
LOCAL_HOSTS = (None, "localhost", "127.0.0.1", "::1")
SETUP_LOCK = 0x43415245  # So that copies starting together create the table one at a time

MAX_CONNECTIONS = 3
CONNECT_TIMEOUT = 15  # Seconds. A Neon database that has gone to sleep takes a few to wake
ACQUIRE_TIMEOUT = 20  # Waiting for a free connection, including opening it
CHECK_TIMEOUT = 5
COMMAND_TIMEOUT = 10
IDLE_LIFETIME = 60  # Close idle connections before the server does


class PostgresStoreError(Exception):
    """The database couldn't be reached or refused a statement. The message is safe to log."""


def _describe(error: Exception) -> str:
    code = getattr(error, "sqlstate", None)
    return f"Postgres failed ({type(error).__name__}{f', SQLSTATE {code}' if code else ''})"


def _name(value: str) -> str:
    """A collection, field or schema name that is safe to use."""
    if not isinstance(value, str) or not NAME.fullmatch(value):
        raise ValueError(f"Not a valid name: {value!r}")
    return value


def _json(value: Any) -> str:
    return json.dumps(value, allow_nan=False)


def _connect_options(url: str) -> Dict[str, Any]:
    """The arguments for asyncpg. Connections to other computers use TLS and check the certificate."""
    parts = urlsplit(url)
    query = parse_qsl(parts.query)
    # asyncpg would send channel_binding, which Neon's connection strings have, to the server as a setting
    kept = [(key, value) for key, value in query if key != "channel_binding"]
    options: Dict[str, Any] = {"dsn": urlunsplit(parts._replace(query=urlencode(kept)))}
    if parts.hostname not in LOCAL_HOSTS and dict(query).get("sslmode") != "disable":
        options["ssl"] = ssl.create_default_context()
    return options


async def _no_reset(connection) -> None:
    """Nothing here changes a session, so a released connection needs no reset (one less round trip)."""


class PostgresStore:
    """Data store backed by Postgres."""

    name = "postgres"

    def __init__(self, url: str, unique: Iterable[Tuple[str, str]] = UNIQUE, schema: str = "public"):
        self._url = url
        self._schema = _name(schema)
        self._table = f'"{self._schema}"."{TABLE}"'
        # Index name to (collection, field)
        self._unique = {
            f"{TABLE}_{hashlib.sha256(f'{c}.{f}'.encode()).hexdigest()[:16]}": (_name(c), _name(f))
            for c, f in unique
        }
        self._pool: Optional[asyncpg.Pool] = None

    def __repr__(self) -> str:
        return f"PostgresStore(schema={self._schema!r})"

    async def connect(self) -> None:
        failure = None
        try:
            self._pool = await asyncpg.create_pool(
                **_connect_options(self._url),
                min_size=0,
                max_size=MAX_CONNECTIONS,
                max_inactive_connection_lifetime=IDLE_LIFETIME,
                statement_cache_size=0,  # A pooled address may give each transaction another server connection
                timeout=CONNECT_TIMEOUT,
                command_timeout=COMMAND_TIMEOUT,
                reset=_no_reset,
            )
            await self._run(self._create_table)
        except PostgresStoreError as e:
            failure = str(e)
        except Exception as e:
            failure = _describe(e)
        if failure:  # Raised out here so that the original error, which may quote the URL, isn't attached
            await self.close()
            raise PostgresStoreError(failure)

    async def _create_table(self, connection) -> None:
        async with connection.transaction():
            await connection.execute("SELECT pg_advisory_xact_lock($1)", SETUP_LOCK)
            if not await connection.fetchval("SELECT 1 FROM pg_namespace WHERE nspname = $1", self._schema):
                await connection.execute(f'CREATE SCHEMA "{self._schema}"')
            await connection.execute(
                f"CREATE TABLE IF NOT EXISTS {self._table} ("
                "seq bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, collection text NOT NULL, doc jsonb NOT NULL)"
            )
            await connection.execute(
                f"CREATE INDEX IF NOT EXISTS {TABLE}_collection ON {self._table} (collection, seq)"
            )
            # DDL takes no parameters. These names have all been checked
            for index, (collection, field) in self._unique.items():
                await connection.execute(
                    f"CREATE UNIQUE INDEX IF NOT EXISTS {index} ON {self._table} ((doc -> '{field}')) "
                    f"WHERE collection = '{collection}' AND doc ? '{field}'"
                )
            for collection, field in sorted(INDEXED - set(self._unique.values())):
                name = f"{TABLE}_by_{hashlib.sha256(f'{collection}.{field}'.encode()).hexdigest()[:16]}"
                await connection.execute(
                    f"CREATE INDEX IF NOT EXISTS {name} ON {self._table} ((doc -> '{field}'), seq) "
                    f"WHERE collection = '{collection}' AND doc ? '{field}'"
                )

    async def close(self) -> None:
        pool, self._pool = self._pool, None
        if pool is None:
            return
        try:
            await asyncio.wait_for(pool.close(), COMMAND_TIMEOUT)
        except Exception:
            pool.terminate()

    async def _run(
        self, operation: Callable[[Any], Awaitable[Any]], record: Optional[Record] = None
    ) -> Any:
        """
        Run one operation on a connection that has just answered.

        A connection the server dropped is found by that check, before anything is sent, so it is safe to try again.
        The operation itself is never repeated: it may have worked even though its answer got lost.
        """
        pool = self._pool
        if pool is None:
            raise RuntimeError("Database not connected. Call connect() first.")
        failure, taken = None, None
        try:
            for attempt in (1, 2):
                async with pool.acquire(timeout=ACQUIRE_TIMEOUT) as connection:
                    try:
                        await connection.execute("SELECT 1", timeout=CHECK_TIMEOUT)
                    except Exception:
                        with suppress(asyncpg.InterfaceError):  # Raised if the pool already took it back
                            connection.terminate()
                        if attempt == 2:
                            raise
                        await pool.expire_connections()  # The others are probably as old
                        continue
                    return await operation(connection)
        except asyncpg.UniqueViolationError as e:
            collection, field = self._unique.get(e.constraint_name, ("?", "?"))
            taken = f"{collection}.{field} {(record or {}).get(field)!r} is already taken"
        except Exception as e:
            failure = _describe(e)
        if taken:
            raise DuplicateRecordError(taken)
        raise PostgresStoreError(failure)

    async def ping(self) -> Dict[str, Any]:
        start = time.time()
        try:
            await self._run(lambda connection: connection.execute("SELECT 1"))
        except (PostgresStoreError, RuntimeError) as e:
            return {"success": False, "error": str(e), "latency_ms": 0}
        return {"success": True, "latency_ms": round((time.time() - start) * 1000, 2)}

    def _where(self, collection: str, filters: Optional[Record]) -> Tuple[str, List[Any]]:
        conditions, values = ["collection = $1"], [_name(collection)]
        for field, value in (filters or {}).items():
            if value is not None and (collection, field) in INDEXED:
                # Written as the index is, or Postgres would read the whole collection. These names come from INDEXES
                values.append(_json(value))
                conditions.append(
                    f"collection = '{collection}' AND doc ? '{field}' AND (doc -> '{field}') = ${len(values)}::jsonb")
                continue
            values += [_name(field), _json(value)]
            # As in MemoryStore, a missing field equals null
            conditions.append(f"coalesce(doc -> ${len(values) - 1}::text, 'null') = ${len(values)}::jsonb")
        return " AND ".join(conditions), values

    def _first(self, where: str) -> str:
        """
        The oldest matching row, locked until the statement ends.

        A caller that waited for the lock checks the row again, and takes the next one if it no longer matches.
        """
        return f"(SELECT seq FROM {self._table} WHERE {where} ORDER BY seq LIMIT 1 FOR UPDATE)"

    async def find(
        self,
        collection: str,
        filters: Optional[Record] = None,
        sort_desc: Optional[str] = None,
        skip: int = 0,
        limit: int = 0,
        leave_out: Sequence[str] = (),
    ) -> List[Record]:
        where, values = self._where(collection, filters)
        order = "seq"
        if sort_desc:
            values.append(_name(sort_desc))
            key = f"${len(values)}::text"
            # Numbers by value and text by code point, as Python does. Missing, null and "" come last
            order = (
                f"CASE WHEN jsonb_typeof(doc -> {key}) = 'number' THEN (doc ->> {key})::numeric END DESC NULLS LAST, "
                f"""nullif(doc ->> {key}, '') COLLATE "C" DESC NULLS LAST, seq"""
            )
        values += [limit or None, skip]
        values.append([_name(field) for field in leave_out])
        query = (
            f"SELECT doc - ${len(values)}::text[] AS doc FROM {self._table} WHERE {where} ORDER BY {order} "
            f"LIMIT ${len(values) - 2}::bigint OFFSET ${len(values) - 1}::bigint"
        )
        rows = await self._run(lambda connection: connection.fetch(query, *values))
        return [json.loads(row["doc"]) for row in rows]

    async def find_one(self, collection: str, filters: Record) -> Optional[Record]:
        records = await self.find(collection, filters, limit=1)
        return records[0] if records else None

    async def count(self, collection: str, filters: Optional[Record] = None) -> int:
        where, values = self._where(collection, filters)
        query = f"SELECT count(*) FROM {self._table} WHERE {where}"
        return await self._run(lambda connection: connection.fetchval(query, *values))

    async def insert(self, collection: str, record: Record) -> str:
        new_id = uuid.uuid4().hex[:24]
        values = [_name(collection), _json({**record, "_id": new_id})]
        query = f"INSERT INTO {self._table} (collection, doc) VALUES ($1, $2::jsonb)"
        await self._run(lambda connection: connection.execute(query, *values), record)
        return new_id

    async def update_one(self, collection: str, filters: Record, changes: Record) -> Optional[Record]:
        where, values = self._where(collection, filters)
        values.append(_json(changes))
        query = (
            f"UPDATE {self._table} SET doc = doc || ${len(values)}::jsonb "
            f"WHERE seq = {self._first(where)} RETURNING doc"
        )
        doc = await self._run(lambda connection: connection.fetchval(query, *values), changes)
        return json.loads(doc) if doc else None

    async def delete_one(self, collection: str, filters: Record) -> Optional[Record]:
        where, values = self._where(collection, filters)
        query = f"DELETE FROM {self._table} WHERE seq = {self._first(where)} RETURNING doc"
        doc = await self._run(lambda connection: connection.fetchval(query, *values))
        return json.loads(doc) if doc else None
