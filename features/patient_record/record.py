"""The shared patient record: FHIR Patient and Observation resources in CarePath's data store.

Growth measurements and lab results both live here, and everything that shows them reads from here.
Each stored record is the FHIR resource plus the few fields the store can filter on.
"""
import asyncio
import random
import time
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable, Iterable, List, Optional

from features.patient_record.resources import Resource, problems
from service_db_api.db.base import DataStore, DuplicateRecordError, Record

PATIENTS = "fhir_patients"
OBSERVATIONS = "fhir_observations"

LABS = "laboratory"
VITALS = "vital-signs"

# Who added a patient. Details from CarePath itself are trusted; a lab message is outside text.
CAREPATH = "carepath"
LAB_FEED = "lab-feed"

LOCK_SECONDS = 30  # A lock left behind by a crash frees itself after this
SEED_SECONDS = 120


class ChangedMeanwhileError(Exception):
    """Raised when someone else changed the record first."""


class PatientRecord:
    def __init__(self, store: DataStore):
        self.store = store

    # Patients

    async def patients(self, source: Optional[str] = None) -> List[Resource]:
        """Every patient, or only those that one part of CarePath added."""
        return [r["resource"] for r in await self.store.find(PATIENTS, {"source": source} if source else None)]

    async def patient(self, mrn: str) -> Optional[Resource]:
        record = await self.store.find_one(PATIENTS, {"id": mrn})
        return record["resource"] if record else None

    async def add_patient(self, resource: Resource, source: str) -> bool:
        """Add a patient. Returns False if the id is already there: a later source never rewrites who someone is."""
        try:
            await self.store.insert(PATIENTS, {"id": resource["id"], "source": source, "resource": resource})
        except DuplicateRecordError:
            return False
        return True

    async def came_from(self, mrn: str) -> Optional[str]:
        """Which part of CarePath added a patient."""
        record = await self.store.find_one(PATIENTS, {"id": mrn})
        return record["source"] if record else None

    # Observations. A record holds: id, mrn, category, order, panel, message_key, version, previous, resource

    async def observations(self, mrn: str, category: Optional[str] = None) -> List[Record]:
        """A patient's observations, oldest first."""
        filters = {"mrn": mrn, **({"category": category} if category else {})}
        found = await self.store.find(OBSERVATIONS, filters)
        return sorted(found, key=lambda r: (r["resource"]["effectiveDateTime"], r["id"]))

    async def observation(self, id: str) -> Optional[Record]:
        return await self.store.find_one(OBSERVATIONS, {"id": id})

    async def order(self, order: str) -> List[Record]:
        """The results of one lab order."""
        return await self.store.find(OBSERVATIONS, {"order": order})

    async def add(self, resource: Resource, category: str, **details: Any) -> bool:
        """Add an observation. Returns False if its id is already there, and then changes nothing."""
        self._check(resource)
        try:
            await self.store.insert(OBSERVATIONS, {
                "id": resource["id"],
                "mrn": resource["subject"]["reference"].removeprefix("Patient/"),
                "category": category,
                "version": 1,
                "previous": [],
                **details,
                "resource": resource,
            })
        except DuplicateRecordError:
            return False
        return True

    async def correct(self, current: Record, resource: Resource, **details: Any) -> None:
        """Replace an observation, keeping its earlier values. Fails if it changed since it was read."""
        self._check(resource)
        old = current["resource"]
        earlier = {key: old[key] for key in ("valueQuantity", "valueString") if key in old}
        updated = await self.store.update_one(
            OBSERVATIONS,
            {"id": current["id"], "version": current["version"]},
            {
                "version": current["version"] + 1,
                "previous": [*current["previous"], earlier],
                **details,
                "resource": {**resource, "meta": {"versionId": str(current["version"] + 1)}},
            },
        )
        if not updated:
            raise ChangedMeanwhileError(f"Observation {current['id']} was changed by someone else")

    @staticmethod
    def _check(resource: Resource) -> None:
        found = problems(resource)
        if found:
            raise ValueError("; ".join(found))

    # Working together. These go through the store, so they also hold between copies of the app.

    @asynccontextmanager
    async def lock(self, keys: Iterable[str], wait: float = 10):
        """Hold several locks. Taken in sorted order, so two callers can't each wait for the other."""
        owner = uuid.uuid4().hex
        held: List[str] = []
        deadline = time.monotonic() + wait
        try:
            for key in sorted(set(keys)):
                while not await self._take_lock(key, owner):
                    if time.monotonic() > deadline:
                        raise TimeoutError(f"Waited too long for {key}")
                    await asyncio.sleep(random.uniform(0.005, 0.03))
                held.append(key)
            yield
        finally:
            for key in held:
                await self.store.delete_one("record_locks", {"key": key, "owner": owner})

    async def _take_lock(self, key: str, owner: str) -> bool:
        try:
            await self.store.insert(
                "record_locks", {"key": key, "owner": owner, "expires_at": time.time() + LOCK_SECONDS}
            )
            return True
        except DuplicateRecordError:
            holder = await self.store.find_one("record_locks", {"key": key})
            if holder and holder["expires_at"] < time.time():
                await self.store.delete_one("record_locks", {"key": key, "owner": holder["owner"]})
            return False

    async def seed_once(self, name: str, seed: Callable[[], Awaitable[None]]) -> bool:
        """
        Run a seed unless this data store already has it, or another copy of the app is loading it now.

        A seed that was cut short runs again, so seeds must be safe to repeat.
        """
        claim = {"state": "loading", "owner": uuid.uuid4().hex, "expires_at": time.time() + SEED_SECONDS}
        try:
            await self.store.insert("record_seeds", {"key": name, **claim})
        except DuplicateRecordError:
            current = await self.store.find_one("record_seeds", {"key": name})
            if not current or current["state"] == "done" or current["expires_at"] > time.time():
                return False
            if not await self.store.update_one("record_seeds", {"key": name, "owner": current["owner"]}, claim):
                return False
        await seed()
        await self.store.update_one("record_seeds", {"key": name, "owner": claim["owner"]},
                                    {"state": "done", "done_at": datetime.now(timezone.utc).isoformat()})
        return True
