"""
How long the hub may run in a day. On Cloud Run its instance is large and is paid for while it's up: from a call until
about 15 minutes after the last one. So each call counts the up time that it adds, the idle time after it included, and the
app stops calling when the day's (UTC) minutes are used up. They are counted for everyone together and for each visitor.
"""
import asyncio
import hashlib
from datetime import datetime, timezone
from typing import Callable, Optional

from fastapi import HTTPException

from service_db_api.db.base import DataStore, DuplicateRecordError

COLLECTION = "hub_minutes"  # One record for everyone, and one for each visitor's address (hashed)
IDLE = 15  # Minutes the instance stays up after a call
USED_UP = "The data hub has used its running time for today. It can be used again tomorrow (the day starts at midnight UTC)."
SHARE_USED_UP = ("You have used your share of the data hub's running time for today. "
                 "You can use it again tomorrow (the day starts at midnight UTC).")
BUSY = "The data hub is busy. Please try again."


def now() -> datetime:
    return datetime.now(timezone.utc)


class Minutes:
    def __init__(self, store: DataStore, clock: Callable[[], datetime] = now):
        self._store = store
        self._clock = clock
        self._lock = asyncio.Lock()

    async def use(self, per_day: int, address: str, per_visitor: int, refuse: bool = True) -> None:
        """
        Count a call, before it's made: 503 if the day's minutes don't cover it, 429 if the visitor's don't. 0: no limit.
        After the call, `refuse=False` adds the time it took, whatever the limits say.
        """
        visitor = "address:" + hashlib.sha256(address.encode()).hexdigest()
        counted = [(key, limit, refused) for key, limit, refused in (
            ("hub", per_day, HTTPException(503, USED_UP)), (visitor, per_visitor, HTTPException(429, SHARE_USED_UP)),
        ) if limit]
        async with self._lock:
            if refuse:
                for key, limit, refused in counted:
                    _, record = await self._plan(key)
                    if record["minutes"] > limit:
                        raise refused
            for key, _, _ in counted:
                await self._add(key)

    async def _plan(self, key: str) -> tuple[Optional[dict], dict]:
        """The record as it is, and as it would be after a call now."""
        moment = self._clock()
        day, minute = moment.date().isoformat(), int(moment.timestamp() // 60)
        midnight = minute - moment.hour * 60 - moment.minute
        old = await self._store.find_one(COLLECTION, {"key": key})
        until = old["until"] if old else 0  # The minute up to which the up time is counted
        # On a new day, the idle time that runs on past midnight is the new day's already
        used = old["minutes"] if old and old["day"] == day else max(0, until - midnight)
        new_until = max(until, minute + IDLE + 1)  # This minute, and the idle time after it
        return old, {"day": day, "minutes": used + new_until - max(until, minute), "until": new_until}

    async def _add(self, key: str) -> None:
        for _ in range(5):  # Another copy may write between our read and write
            old, new = await self._plan(key)
            if old is None:
                try:
                    await self._store.insert(COLLECTION, {"key": key, "version": 1, **new})
                    return
                except DuplicateRecordError:
                    continue
            if all(old[name] == value for name, value in new.items()):
                return
            if await self._store.update_one(COLLECTION, {"key": key, "version": old["version"]},
                                            {**new, "version": old["version"] + 1}):
                return
        raise HTTPException(503, BUSY)
