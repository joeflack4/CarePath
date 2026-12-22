"""A database if it can be reached at the start, and memory if not. For one copy of the app: several would each see their own data."""
import asyncio
import logging
from typing import Any, Optional

from service_db_api.db.base import DataStore

logger = logging.getLogger(__name__)

PATIENCE = 45  # Seconds. The first start also loads the synthetic data


class StoreOrMemory:
    def __init__(self, database: DataStore, memory: DataStore):
        self._database, self._memory = database, memory
        self._store: Optional[DataStore] = None

    @property
    def name(self) -> str:
        return (self._store or self._database).name

    async def connect(self) -> None:
        try:
            await asyncio.wait_for(self._database.connect(), PATIENCE)
            if not (await self._database.ping())["success"]:
                raise ConnectionError
            self._store = self._database
            return
        except Exception as error:  # Only its kind: the message may hold the address
            logger.error("The database %s can't be used (%s). Everything is kept in memory until the next start",
                         self._database.name, type(error).__name__)
        try:
            await self._database.close()
        except Exception:
            logger.warning("The database could not be closed")
        await self._memory.connect()
        self._store = self._memory

    def __getattr__(self, method: str) -> Any:
        """Everything else is up to the store in use."""
        if method.startswith("_") or self._store is None:
            raise AttributeError(method)
        return getattr(self._store, method)
