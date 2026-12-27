"""
How long the hub may run in a day. On Cloud Run its instance is large and is paid for while it's used, so the app counts
the minutes (UTC) in which it called it, and stops calling when the day's are used up.
"""
import asyncio
from datetime import datetime, timezone
from typing import Callable

from fastapi import HTTPException

from service_db_api.db.base import DataStore, DuplicateRecordError

COLLECTION = "hub_minutes"  # One record
IDLE = 15  # Minutes. After this long without a call the instance has stopped, and it ran about as long after the last one
USED_UP = "The data hub has used its running time for today. It can be used again tomorrow (the day starts at midnight UTC)."


def now() -> datetime:
    return datetime.now(timezone.utc)


class Minutes:
    def __init__(self, store: DataStore, clock: Callable[[], datetime] = now):
        self._store = store
        self._clock = clock
        self._lock = asyncio.Lock()

    async def use(self, per_day: int) -> None:
        """Count this minute before a call, or answer 503 if it's over the day's limit. 0: no limit."""
        if not per_day:
            return
        async with self._lock:
            for _ in range(5):  # Another copy may write between our read and write
                moment = self._clock()
                day, minute = moment.date().isoformat(), int(moment.timestamp() // 60)
                old = await self._store.find_one(COLLECTION, {"key": "hub"})
                used = old["minutes"] if old and old["day"] == day else 0
                last = old["last"] if old else None
                add = 0
                if last is None or minute - last >= IDLE:
                    add = IDLE + 1  # A start: this minute, and the idle time that will follow it
                elif minute > last or used == 0:
                    add = 1
                if used + add > per_day:
                    raise HTTPException(503, USED_UP)
                if not add:
                    return
                new = {"day": day, "minutes": used + add, "last": minute}
                if old is None:
                    try:
                        await self._store.insert(COLLECTION, {"key": "hub", "version": 1, **new})
                        return
                    except DuplicateRecordError:
                        continue
                if await self._store.update_one(COLLECTION, {"key": "hub", "version": old["version"]},
                                                {**new, "version": old["version"] + 1}):
                    return
            raise HTTPException(503, "The data hub is busy. Please try again.")
