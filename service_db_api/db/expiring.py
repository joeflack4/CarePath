"""Short-lived secrets, such as sign-in sessions and codes, kept in the data store.

With MongoDB every copy of the app shares them. They expire, and the oldest go first when there are too many,
so visitors can't fill the store.
"""
import hashlib
import secrets
import time
from typing import Any, Dict, Optional

from service_db_api.db.base import DataStore


def _hash(secret: str) -> str:
    # The store never holds the secret itself
    return hashlib.sha256(secret.encode()).hexdigest()


class ExpiringRecords:
    def __init__(self, store: DataStore, collection: str, ttl: float, limit: int = 1000):
        self._store = store
        self._collection = collection
        self._ttl = ttl
        self._limit = limit

    async def add(self, value: Dict[str, Any], ttl: Optional[float] = None) -> str:
        """Keep a value and return the new secret that finds it."""
        secret = secrets.token_urlsafe(32)
        now = time.time()
        await self._store.insert(self._collection, {
            "key": _hash(secret), "value": value, "created_at": now, "expires_at": now + (ttl or self._ttl)
        })
        for old in await self._store.find(self._collection, sort_desc="created_at", skip=self._limit):
            await self._store.delete_one(self._collection, {"key": old["key"]})
        return secret

    async def get(self, secret: str) -> Optional[Dict[str, Any]]:
        return self._current(await self._store.find_one(self._collection, {"key": _hash(secret)}))

    async def replace(self, secret: str, value: Dict[str, Any]) -> None:
        await self._store.update_one(self._collection, {"key": _hash(secret)}, {"value": value})

    async def take(self, secret: str) -> Optional[Dict[str, Any]]:
        """Return the value and remove it. Of several callers, only one gets it."""
        return self._current(await self._store.delete_one(self._collection, {"key": _hash(secret)}))

    @staticmethod
    def _current(record: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
        return record["value"] if record and record["expires_at"] > time.time() else None
