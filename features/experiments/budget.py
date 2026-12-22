"""What all runs together may spend and start in a day. Kept in the database, so that a restart doesn't reset it."""
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Dict, Optional

from service_db_api.db.base import DataStore, DuplicateRecordError

DAYS = "experiment_days"


def today() -> str:
    return datetime.now(timezone.utc).date().isoformat()


class Budget:
    def __init__(self, store: DataStore, daily_usd: float, runs_per_day: int):
        self._store, self._daily_usd, self._runs = store, daily_usd, runs_per_day

    async def _day(self, day: str) -> Dict[str, Any]:
        found = await self._store.find_one(DAYS, {"day": day})
        if found:
            return found
        try:
            await self._store.insert(DAYS, {"day": day, "revision": 0, "spent_usd": 0.0, "runs": 0})
        except DuplicateRecordError:
            pass  # Another request was first
        return await self._store.find_one(DAYS, {"day": day})

    async def _change(self, day: str, change: Callable[[Dict[str, Any]], Optional[Dict[str, Any]]]) -> bool:
        """Apply a change to what is saved now, however many requests do so at once. False if `change` says no."""
        while True:
            saved = await self._day(day)
            changes = change(saved)
            if changes is None:
                return False
            if await self._store.update_one(DAYS, {"day": day, "revision": saved["revision"]},
                                            {**changes, "revision": saved["revision"] + 1}):
                return True

    async def count_start(self) -> bool:
        """Count one more run, or answer False if there were enough today."""
        return await self._change(today(), lambda d: {"runs": d["runs"] + 1} if d["runs"] < self._runs else None)

    async def reserve(self, day: str, usd: float) -> bool:
        """
        Set money aside before a call, so that calls at the same time can't pass the limit together.

        If the app stops before `settle`, it stays counted as spent. That errs on the safe side.
        """
        return await self._change(day, lambda d: {"spent_usd": round(d["spent_usd"] + usd, 8)}
                                  if d["spent_usd"] + usd <= self._daily_usd + 1e-9 else None)

    async def settle(self, day: str, reserved: float, spent: float) -> None:
        await self._change(day, lambda d: {"spent_usd": round(max(d["spent_usd"] - reserved + spent, 0), 8)})

    async def status(self) -> Dict[str, Any]:
        now = datetime.now(timezone.utc)
        saved = await self._store.find_one(DAYS, {"day": now.date().isoformat()}) or {"spent_usd": 0.0, "runs": 0}
        tomorrow = (now + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
        return {
            "daily_usd": self._daily_usd, "spent_today_usd": round(saved["spent_usd"], 6),
            "left_today_usd": round(max(self._daily_usd - saved["spent_usd"], 0), 6),
            "runs_left_today": max(self._runs - saved["runs"], 0), "resets_at": tomorrow.isoformat(),
        }
