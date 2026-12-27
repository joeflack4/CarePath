"""
The documents and their passages in Postgres with pgvector, searched by meaning and by words.

There is no approximate (HNSW or IVFFlat) index on purpose. There are a few thousand passages, so comparing all of them is exact and takes
milliseconds. Such an index would pick its candidates before the collection is looked at, and could miss passages of the smaller one.

The served app only reads, except the table `spending`. scripts/load_guidelines.py makes the tables and writes the rest.
"""
import asyncio
import json
from datetime import date
from typing import Any, Dict, List, NamedTuple, Optional, Sequence

import asyncpg

from carepath_common.postgres import connect_options
from service_chat.vector.embedder import Embedder
from service_chat.vector.store import NAME
from service_guidelines import documents as files
from service_guidelines.urls import with_fragment

CANDIDATES = 30  # From each of the two searches
FUSION_K = 60  # Reciprocal rank fusion: a passage scores 1 / (K + its rank) in each search that finds it
PER_DOCUMENT = 3  # So that one long document doesn't fill a result
WORDS_WEIGHT = 0.7  # Of the search by words, beside 1 for meaning. Chosen on the "tune" questions (evals/guideline_search.py)
MODES = ("both", "meaning", "words")
COLUMNS = ("p.id, p.document_id, p.section, p.heading, p.body, d.collection, d.source, d.number, d.title, d.url, d.published, d.version, "
           "d.retrieved")
DOCUMENT_COLUMNS = ("d.id, d.collection, d.source, d.number, d.title, d.url, d.published, d.version, d.retrieved, "
                    "(SELECT count(*) FROM {s}.passages p WHERE p.document_id = d.id)::int AS passages")


class Changes(NamedTuple):
    embedded: int
    kept: int
    removed: int


def _vector(values: Sequence[float]) -> str:
    return "[" + ",".join(f"{value:.7g}" for value in values) + "]"


def _passage(row: asyncpg.Record, score: float, url_text: Optional[str] = None) -> Dict[str, Any]:
    return {
        "id": row["id"], "document_id": row["document_id"], "collection": row["collection"], "source": row["source"], "number": row["number"],
        "title": row["title"], "section": row["heading"], "section_position": row["section"], "text": row["body"],
        "url": with_fragment(row["url"], url_text or row["body"]), "published": row["published"], "version": row["version"],
        "retrieved": row["retrieved"], "score": round(score, 6),
    }


class Store:
    def __init__(self, url: str, embedder: Embedder, schema: str = "guidelines", timeout: float = 10):
        if not NAME.fullmatch(schema):
            raise ValueError("Not a valid schema name")
        self._url, self.schema, self.embedder, self._timeout = url, schema, embedder, timeout
        self._s = f'"{schema}"'
        self._pool: Optional[asyncpg.Pool] = None

    def __repr__(self) -> str:  # Never the address: it has the password
        return f"Store(schema={self.schema!r})"

    async def _connections(self) -> asyncpg.Pool:
        if self._pool is None:
            pool = await asyncpg.create_pool(**connect_options(self._url), min_size=0, max_size=4, statement_cache_size=0,
                                             timeout=10, command_timeout=self._timeout, max_inactive_connection_lifetime=60)
            if self._pool is None:
                self._pool = pool
            else:  # Another request got there first
                await pool.close()
        return self._pool

    async def _fetch(self, query: str, *values) -> List[asyncpg.Record]:
        return await (await self._connections()).fetch(query, *values)

    async def close(self) -> None:
        pool, self._pool = self._pool, None
        if pool:
            try:
                await asyncio.wait_for(pool.close(), 5)
            except Exception:
                pool.terminate()

    # Writing: only the load script

    async def setup(self) -> None:
        """Create what is missing. The extension and the schema need rights that the database user may not have, so only if missing."""
        size = int(getattr(self.embedder, "SIZE", 384))
        s = self._s
        async with (await self._connections()).acquire() as connection:
            async with connection.transaction():
                if not await connection.fetchval("SELECT 1 FROM pg_extension WHERE extname = 'vector'"):
                    await connection.execute("CREATE EXTENSION IF NOT EXISTS vector")
                if not await connection.fetchval("SELECT 1 FROM pg_namespace WHERE nspname = $1", self.schema):
                    await connection.execute(f"CREATE SCHEMA {s}")
                await connection.execute(f"""
                    CREATE TABLE IF NOT EXISTS {s}.documents (id text PRIMARY KEY, collection text NOT NULL, source text NOT NULL, number text,
                        title text NOT NULL, url text NOT NULL, published text, version text NOT NULL, retrieved text NOT NULL);
                    CREATE TABLE IF NOT EXISTS {s}.sections (document_id text NOT NULL REFERENCES {s}.documents ON DELETE CASCADE,
                        position int NOT NULL, heading text NOT NULL, body text NOT NULL, PRIMARY KEY (document_id, position));
                    CREATE TABLE IF NOT EXISTS {s}.passages (id text PRIMARY KEY,
                        document_id text NOT NULL REFERENCES {s}.documents ON DELETE CASCADE, collection text NOT NULL, section int NOT NULL,
                        position int NOT NULL, title text NOT NULL, heading text NOT NULL, body text NOT NULL, content_hash text NOT NULL,
                        model text NOT NULL, embedding vector({size}) NOT NULL,
                        words tsvector GENERATED ALWAYS AS (to_tsvector('english', title || ' ' || heading || ' ' || body)) STORED);
                    CREATE INDEX IF NOT EXISTS passages_words ON {s}.passages USING gin (words);
                    CREATE TABLE IF NOT EXISTS {s}.loads (revision text NOT NULL, at timestamptz NOT NULL DEFAULT now(), counts jsonb NOT NULL);
                    CREATE TABLE IF NOT EXISTS {s}.spending (day date PRIMARY KEY, usd numeric NOT NULL, asks int NOT NULL);
                """)

    async def sync(self, documents: Sequence[files.Document]) -> Changes:
        """Make the database match these documents: embed only new and changed passages, remove what's gone. All or nothing."""
        s, model = self._s, self.embedder.name
        wanted = {p.id: (d, p) for d in documents for p in files.passages(d)}
        stored = {r["id"]: (r["content_hash"], r["model"]) for r in await self._fetch(f"SELECT id, content_hash, model FROM {s}.passages")}
        # A passage may only have moved, which its text's hash shows
        known = {r["content_hash"]: r["vector"] for r in await self._fetch(
            f"SELECT content_hash, embedding::text AS vector FROM {s}.passages WHERE model = $1", model)}
        new = {p.content_hash: p.embed_text for _, p in wanted.values() if p.content_hash not in known}
        if new:
            vectors = await asyncio.to_thread(self.embedder.documents, list(new.values()))
            known.update(zip(new, map(_vector, vectors)))
        changed = sum(1 for key, (_, p) in wanted.items() if stored.get(key) != (p.content_hash, model))
        counts = {"documents": len(documents), "passages": len(wanted)}
        async with (await self._connections()).acquire() as connection:
            async with connection.transaction():
                await connection.execute(f"DELETE FROM {s}.passages WHERE NOT id = ANY($1::text[])", list(wanted))
                await connection.execute(f"DELETE FROM {s}.documents WHERE NOT id = ANY($1::text[])", [d.id for d in documents])
                await connection.executemany(
                    f"INSERT INTO {s}.documents VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9) ON CONFLICT (id) DO UPDATE SET "
                    "collection = excluded.collection, source = excluded.source, number = excluded.number, title = excluded.title, "
                    "url = excluded.url, published = excluded.published, version = excluded.version, retrieved = excluded.retrieved",
                    [(d.id, d.collection, d.source, d.number, d.title, d.url, d.published, d.version, d.retrieved) for d in documents])
                await connection.execute(f"DELETE FROM {s}.sections")
                await connection.executemany(f"INSERT INTO {s}.sections VALUES ($1, $2, $3, $4)",
                                             [(d.id, n, x.heading, x.text) for d in documents for n, x in enumerate(d.sections)])
                await connection.executemany(
                    f"INSERT INTO {s}.passages (id, document_id, collection, section, position, title, heading, body, content_hash, model, "
                    "embedding) VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11::vector) ON CONFLICT (id) DO UPDATE SET "
                    "collection = excluded.collection, section = excluded.section, position = excluded.position, title = excluded.title, "
                    "heading = excluded.heading, body = excluded.body, content_hash = excluded.content_hash, model = excluded.model, "
                    "embedding = excluded.embedding",
                    [(p.id, d.id, d.collection, p.section, p.position, d.title, p.heading, p.text, p.content_hash, model, known[p.content_hash])
                     for d, p in wanted.values()])
                await connection.execute(f"INSERT INTO {s}.loads (revision, counts) VALUES ($1, $2::jsonb)",
                                         files.revision(list(documents)), json.dumps(counts))
        return Changes(changed, len(wanted) - changed, len(set(stored) - set(wanted)))

    # Reading

    async def state(self) -> Dict[str, Any]:
        s = self._s
        row = (await self._fetch(
            f"SELECT (SELECT count(*) FROM {s}.documents)::int AS documents, (SELECT count(*) FROM {s}.passages)::int AS passages, "
            f"(SELECT revision FROM {s}.loads ORDER BY at DESC LIMIT 1) AS revision"))[0]
        return dict(row)

    async def search(self, query: str, collection: Optional[str] = None, limit: int = 5, mode: str = "both",
                     words_weight: float = WORDS_WEIGHT) -> List[Dict[str, Any]]:
        """The passages that fit the question best. `mode` is for the evaluation, which compares the two searches with both."""
        if mode not in MODES:
            raise ValueError(f"mode is one of {', '.join(MODES)}")
        s, query = self._s, query.replace("\x00", " ")
        ranks: List[List[str]] = []
        if mode != "words":
            vector = _vector(await asyncio.to_thread(self.embedder.query, query))
            ranks.append([r["id"] for r in await self._fetch(
                f"SELECT id FROM {s}.passages WHERE model = $2 AND ($3::text IS NULL OR collection = $3) "
                f"ORDER BY embedding <=> $1::vector, id LIMIT {CANDIDATES}", vector, self.embedder.name, collection)])
        if mode != "meaning":
            # websearch_to_tsquery wants every word, so a long question finds nothing. This wants any of its words, and ranks by how many
            ranks.append([r["id"] for r in await self._fetch(
                f"""WITH q AS (SELECT string_agg('''' || replace(replace(word, '\\', '\\\\'), '''', '''''') || '''', ' | ')::tsquery AS q
                               FROM unnest(tsvector_to_array(to_tsvector('english', $1))) AS word)
                    SELECT id FROM {s}.passages, q WHERE words @@ q.q AND ($2::text IS NULL OR collection = $2)
                    ORDER BY ts_rank_cd(words, q.q) DESC, id LIMIT {CANDIDATES}""", query, collection)])
        scores: Dict[str, float] = {}
        weights = (1.0, words_weight) if mode == "both" else (1.0,)
        for weight, found in zip(weights, ranks):
            for rank, key in enumerate(found, 1):
                scores[key] = scores.get(key, 0) + weight / (FUSION_K + rank)
        ordered = sorted(scores, key=lambda key: (-scores[key], key))
        rows = {r["id"]: r for r in await self._fetch(
            f"SELECT {COLUMNS} FROM {s}.passages p JOIN {s}.documents d ON d.id = p.document_id WHERE p.id = ANY($1::text[])", ordered)}
        results, per_document = [], {}
        for key in ordered:
            row = rows.get(key)
            if row is None or per_document.get(row["document_id"], 0) >= PER_DOCUMENT:
                continue
            per_document[row["document_id"]] = per_document.get(row["document_id"], 0) + 1
            results.append(_passage(row, scores[key]))
            if len(results) == limit:
                break
        return results

    async def documents(self) -> List[Dict[str, Any]]:
        columns = DOCUMENT_COLUMNS.format(s=self._s)
        return [dict(r) for r in await self._fetch(f"SELECT {columns} FROM {self._s}.documents d ORDER BY d.collection, d.source, d.title, d.id")]

    async def _sections(self, document_id: str) -> List[Dict[str, str]]:
        return [{"heading": r["heading"], "text": r["body"]} for r in await self._fetch(
            f"SELECT heading, body FROM {self._s}.sections WHERE document_id = $1 ORDER BY position", document_id)]

    async def document(self, document_id: str) -> Optional[Dict[str, Any]]:
        columns = DOCUMENT_COLUMNS.format(s=self._s)
        rows = await self._fetch(f"SELECT {columns} FROM {self._s}.documents d WHERE d.id = $1", document_id.replace("\x00", ""))
        return {**dict(rows[0]), "sections": await self._sections(rows[0]["id"])} if rows else None

    async def find_document(self, text: str) -> List[Dict[str, Any]]:
        """Documents with this number, or else with these words in their title. With the headings, and each heading's position."""
        text = text.replace("\x00", "").strip()
        number = text.lower().removeprefix("ncd").strip(" #.")
        columns = DOCUMENT_COLUMNS.format(s=self._s)
        rows = await self._fetch(f"SELECT {columns} FROM {self._s}.documents d WHERE lower(d.number) = $1 ORDER BY d.id LIMIT 5", number)
        if not rows:
            rows = await self._fetch(
                f"""SELECT {columns} FROM {self._s}.documents d, plainto_tsquery('english', $1) AS q
                    WHERE to_tsvector('english', d.title) @@ replace(q::text, '&', '|')::tsquery
                    ORDER BY ts_rank(to_tsvector('english', d.title), replace(q::text, '&', '|')::tsquery) DESC, d.id LIMIT 5""", text)
        return [{**dict(row), "headings": [{"position": n, "heading": x["heading"]} for n, x in enumerate(await self._sections(row["id"]))]}
                for row in rows]

    async def section(self, document_id: str, position: int) -> Optional[Dict[str, Any]]:
        """One whole section, as a passage."""
        s = self._s
        rows = await self._fetch(
            f"SELECT d.id || ':s' || x.position AS id, d.id AS document_id, x.position AS section, x.heading, x.body, d.collection, d.source, "
            f"d.number, d.title, d.url, d.published, d.version, d.retrieved FROM {s}.sections x JOIN {s}.documents d ON d.id = x.document_id "
            "WHERE d.id = $1 AND x.position = $2", document_id.replace("\x00", ""), position)
        return _passage(rows[0], 0.0) if rows else None

    # Money: the one thing the served app writes

    async def reserve(self, day: date, usd: float, max_usd: float, max_asks: int) -> Optional[str]:
        """
        Count one question and set money aside for it, unless a day's limit would be passed. Then gives "asks" or "money".

        One statement, so questions at the same moment can't pass a limit together. A limit of 0 asks means none.
        """
        s, most = self._s, max_asks or 2**31 - 1
        row = await self._fetch(
            f"INSERT INTO {s}.spending AS x (day, usd, asks) SELECT $1, $2::float8::numeric, 1 WHERE $2::float8::numeric <= $3::float8::numeric "
            "ON CONFLICT (day) DO UPDATE SET usd = x.usd + excluded.usd, asks = x.asks + 1 "
            "WHERE x.usd + excluded.usd <= $3::float8::numeric AND x.asks < $4 RETURNING day", day, usd, max_usd, most)
        if row:
            return None
        spent = await self._fetch(f"SELECT asks FROM {s}.spending WHERE day = $1", day)
        return "asks" if spent and spent[0]["asks"] >= most else "money"

    async def settle(self, day: date, reserved: float, spent: float) -> None:
        """Put what the question did cost in place of what was set aside."""
        await self._fetch(f"UPDATE {self._s}.spending SET usd = greatest(usd - $2::float8::numeric + $3::float8::numeric, 0) WHERE day = $1",
                          day, reserved, spent)

    async def spent(self, day: date) -> Dict[str, float]:
        rows = await self._fetch(f"SELECT usd::float8 AS usd, asks FROM {self._s}.spending WHERE day = $1", day)
        return dict(rows[0]) if rows else {"usd": 0.0, "asks": 0}
