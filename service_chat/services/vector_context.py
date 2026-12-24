"""
What the chat adds to a question when ENABLE_VECTOR_CONTEXT is true: the passages of this patient's documents and visit notes that are
nearest to it in meaning. Nothing here runs, and no library of it is imported, while the switch is off.

Search only ever helps. Whatever goes wrong, the question is answered from the record as without it.
"""
import asyncio
import logging
import time
from typing import Any, Collection, List, NamedTuple, Optional

from service_chat.config import settings

logger = logging.getLogger(__name__)

_search: Optional[Any] = None  # A SnippetSearch (service_chat/vector/store.py)


class Found(NamedTuple):
    matches: List[Any]  # store.Match, best first
    latency_ms: float
    failed: bool = False


async def start() -> None:
    """Load the model and get ready to search. If that fails, the chat runs without search."""
    global _search
    if not settings.VECTOR_DATABASE_URL:
        logger.error("Search by meaning is on, but VECTOR_DATABASE_URL isn't set. The chat answers without it")
        return
    try:
        from service_chat.vector.embedder import LocalEmbedder
        from service_chat.vector.store import PgVectorSnippets

        embedder = LocalEmbedder(settings.MODEL_CACHE_DIR)
        await asyncio.to_thread(embedder.load)
        _search = PgVectorSnippets(settings.VECTOR_DATABASE_URL, embedder)
    except Exception as e:  # Only the kind: a message might quote the address of the database
        logger.error("Search by meaning can't start (%s). The chat answers without it", type(e).__name__)


async def close() -> None:
    global _search
    search, _search = _search, None
    if search:
        await search.close()


async def find(patient_mrn: str, question: str, leave_out: Collection[str] = ()) -> Optional[Found]:
    """The nearest passages, or None if there is nothing to search with. Never raises."""
    if _search is None:
        return None
    started = time.perf_counter()
    matches, failed = [], False
    try:
        matches = await asyncio.wait_for(
            _search.search(patient_mrn, question, settings.VECTOR_TOP_K, leave_out), settings.VECTOR_TIMEOUT_SECONDS)
    except Exception as e:
        logger.error("Search by meaning failed: %s", type(e).__name__)
        failed = True
    return Found(matches, round((time.perf_counter() - started) * 1000, 2), failed)
