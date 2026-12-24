"""
Snippets and their vectors in Postgres, with the pgvector extension.

Every search is for one patient: the patient is part of the query itself, never a filter on its results. There is no approximate
(HNSW or IVFFlat) index on purpose. Such an index picks candidates before the patient is looked at, and may then miss some. One
patient has few snippets, so comparing all of them is exact and quick, with an ordinary index on the patient.
"""
import asyncio
import hashlib
import re
from typing import Collection, Dict, List, NamedTuple, Optional, Protocol, Sequence, Tuple

import asyncpg

from carepath_common.postgres import connect_options
from service_chat.vector.embedder import Embedder
from service_chat.vector.snippets import Snippet

NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,62}")


class Match(NamedTuple):
    source: str
    source_id: str
    chunk: int
    title: str
    text: str
    score: float  # Cosine similarity: 1 is the same direction


class SnippetSearch(Protocol):
    """The one way the chat searches. Another database would implement this."""

    async def search(self, patient_mrn: str, question: str, limit: int, leave_out: Collection[str] = ()) -> List[Match]: ...


class Changes(NamedTuple):
    embedded: int  # New or changed
    kept: int
    removed: int


def _vector(values: Sequence[float]) -> str:
    return "[" + ",".join(f"{value:.7g}" for value in values) + "]"


def _hash(snippet: Snippet) -> str:
    return hashlib.sha256(f"{snippet.title}\n{snippet.text}".encode()).hexdigest()


class PgVectorSnippets:
    def __init__(self, url: str, embedder: Embedder, schema: str = "public"):
        if not NAME.fullmatch(schema):
            raise ValueError("Not a valid schema name")
        self._url, self._schema, self.embedder = url, schema, embedder
        self._table = f'"{schema}".vector_snippets'
        self._pool: Optional[asyncpg.Pool] = None

    def __repr__(self) -> str:  # Never the address: it has the password
        return f"PgVectorSnippets(schema={self._schema!r})"

    async def _connections(self) -> asyncpg.Pool:
        if self._pool is None:
            pool = await asyncpg.create_pool(**connect_options(self._url), min_size=0, max_size=3, statement_cache_size=0,
                                             timeout=10, command_timeout=10, max_inactive_connection_lifetime=60)
            if self._pool is None:
                self._pool = pool
            else:  # Another question got there first
                await pool.close()
        return self._pool

    async def close(self) -> None:
        pool, self._pool = self._pool, None
        if pool:
            try:
                await asyncio.wait_for(pool.close(), 5)
            except Exception:
                pool.terminate()

    async def setup(self) -> None:
        """Create what is missing. Only the script that writes snippets does this: the chat only reads."""
        async with (await self._connections()).acquire() as connection:
            async with connection.transaction():
                await connection.execute("CREATE EXTENSION IF NOT EXISTS vector")
                if not await connection.fetchval("SELECT 1 FROM pg_namespace WHERE nspname = $1", self._schema):
                    await connection.execute(f'CREATE SCHEMA "{self._schema}"')
                await connection.execute(
                    f"CREATE TABLE IF NOT EXISTS {self._table} (patient_mrn text NOT NULL, source text NOT NULL, "
                    "source_id text NOT NULL, chunk int NOT NULL, title text NOT NULL, body text NOT NULL, "
                    "content_hash text NOT NULL, model text NOT NULL, embedding vector NOT NULL, "
                    "PRIMARY KEY (patient_mrn, source, source_id, chunk))"
                )

    async def sync(self, patient_mrn: str, snippets: Sequence[Snippet]) -> Changes:
        """
        Make one patient's stored snippets match these: embed the new and changed ones, and remove the rest.

        Running it again with the same text changes nothing and embeds nothing. It's all or nothing.
        """
        if any(snippet.patient_mrn != patient_mrn for snippet in snippets):
            raise ValueError("A snippet of another patient")
        wanted: Dict[Tuple[str, str, int], Snippet] = {(s.source, s.source_id, s.chunk): s for s in snippets}
        async with (await self._connections()).acquire() as connection:
            stored = {(row["source"], row["source_id"], row["chunk"]): (row["content_hash"], row["model"])
                      for row in await connection.fetch(
                          f"SELECT source, source_id, chunk, content_hash, model FROM {self._table} WHERE patient_mrn = $1", patient_mrn)}
            changed = [(key, s) for key, s in wanted.items() if stored.get(key) != (_hash(s), self.embedder.name)]
            vectors = await asyncio.to_thread(self.embedder.documents, [f"{s.title}\n{s.text}" for _, s in changed]) if changed else []
            gone = [key for key in stored if key not in wanted]
            async with connection.transaction():
                await connection.executemany(
                    f"DELETE FROM {self._table} WHERE patient_mrn = $1 AND source = $2 AND source_id = $3 AND chunk = $4",
                    [(patient_mrn, *key) for key in gone])
                await connection.executemany(
                    f"INSERT INTO {self._table} (patient_mrn, source, source_id, chunk, title, body, content_hash, model, embedding) "
                    "VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9::vector) ON CONFLICT (patient_mrn, source, source_id, chunk) "
                    "DO UPDATE SET title = excluded.title, body = excluded.body, content_hash = excluded.content_hash, "
                    "model = excluded.model, embedding = excluded.embedding",
                    [(patient_mrn, *key, s.title, s.text, _hash(s), self.embedder.name, _vector(vector))
                     for (key, s), vector in zip(changed, vectors)])
        return Changes(len(changed), len(wanted) - len(changed), len(gone))

    async def patients(self) -> List[str]:
        async with (await self._connections()).acquire() as connection:
            return [row[0] for row in await connection.fetch(f"SELECT DISTINCT patient_mrn FROM {self._table} ORDER BY 1")]

    async def search(self, patient_mrn: str, question: str, limit: int, leave_out: Collection[str] = ()) -> List[Match]:
        """This patient's snippets that are nearest to the question in meaning, without those of the sources in `leave_out`."""
        if not patient_mrn:
            raise ValueError("A search is always for one patient")
        vector = _vector(await asyncio.to_thread(self.embedder.query, question))
        async with (await self._connections()).acquire() as connection:
            rows = await connection.fetch(
                f"SELECT source, source_id, chunk, title, body, 1 - (embedding <=> $3::vector) AS score FROM {self._table} "
                "WHERE patient_mrn = $1 AND model = $2 AND NOT source_id = ANY($5::text[]) "
                "ORDER BY embedding <=> $3::vector, source, source_id, chunk LIMIT $4",
                patient_mrn, self.embedder.name, vector, limit, list(leave_out))
        return [Match(row["source"], row["source_id"], row["chunk"], row["title"], row["body"], row["score"]) for row in rows]
