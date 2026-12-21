"""Signed-in sessions, kept in the data store so that every copy of the app knows them."""
from typing import Optional

from carepath_common.access import User
from service_db_api.db.base import DataStore
from service_db_api.db.expiring import ExpiringRecords

SESSION_SECONDS = 8 * 3600
MAX_SESSIONS = 5000


class Sessions:
    def __init__(self, store: DataStore):
        self._sessions = ExpiringRecords(store, "sessions", SESSION_SECONDS, MAX_SESSIONS)
        # What the growth chart holds for a session, found with the same id
        self.charts = ExpiringRecords(store, "growth_sessions", SESSION_SECONDS, MAX_SESSIONS)

    async def start(self, user: User) -> str:
        """Begin a session and return its id: random, and stored only as a hash."""
        return await self._sessions.add({"role": user.role, "mrn": user.mrn})

    async def user(self, id: str) -> Optional[User]:
        return await self.user_by_key(self.key(id))

    async def user_by_key(self, key: str) -> Optional[User]:
        """As `user`, for records that belong to a session but mustn't hold its id."""
        value = await self._sessions.get_by_key(key)
        return User(value["role"], value["mrn"]) if value else None

    @staticmethod
    def key(id: str) -> str:
        return ExpiringRecords.key(id)

    async def end(self, id: str) -> None:
        """End a session. Launches, FHIR tokens and charts opened in it stop working with it."""
        await self._sessions.take(id)
        await self.charts.take(id)
