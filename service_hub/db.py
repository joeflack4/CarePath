"""The hub's PostgreSQL: the pool, the tables of schema.sql, and the history of each record."""
import json
import ssl
from pathlib import Path
from typing import Any, Dict, Optional
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import asyncpg

from carepath_common.postgres import connect_options

SCHEMA = Path(__file__).resolve().parent / "schema.sql"


def options(url: str) -> Dict[str, Any]:
    """As for the rest of CarePath, and with sslrootcert in the URL for a server with its own authority (RDS)."""
    parts = urlsplit(url)
    query = dict(parse_qsl(parts.query))
    authority = query.pop("sslrootcert", None)
    found = connect_options(urlunsplit(parts._replace(query=urlencode(query))))
    if authority:
        found["ssl"] = ssl.create_default_context(cafile=authority)
    return found


async def _codecs(connection: asyncpg.Connection) -> None:
    await connection.set_type_codec("jsonb", schema="pg_catalog", encoder=json.dumps, decoder=json.loads)


async def connect(url: str, apply_schema: bool = True) -> asyncpg.Pool:
    # No cached statements: a pooler such as Neon's may give each transaction another connection
    pool = await asyncpg.create_pool(min_size=1, max_size=8, init=_codecs, statement_cache_size=0, command_timeout=30, **options(url))
    if apply_schema:
        async with pool.acquire() as connection, connection.transaction():
            await connection.execute("SELECT pg_advisory_xact_lock(hashtext('carepath-hub-schema'))")  # One copy at a time
            await connection.execute(SCHEMA.read_text(encoding="utf-8"))
    return pool


async def event(connection: asyncpg.Connection, record_id: Any, what: str, who: str, detail: Optional[dict] = None) -> None:
    """A line of a record's history. Call it in the transaction that changes the record."""
    await connection.execute("INSERT INTO hub.events (record_id, what, who, detail) VALUES ($1, $2, $3, $4)", record_id, what, who, detail or {})
