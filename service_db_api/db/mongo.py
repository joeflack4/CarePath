"""MongoDB data store."""
import logging
import time
from typing import Any, Dict, List, Optional

from bson import ObjectId
from motor.motor_asyncio import AsyncIOMotorClient, AsyncIOMotorDatabase
from pymongo import MongoClient
from pymongo.errors import PyMongoError

from service_db_api.db.base import Record
from service_db_api.db.seed import read_synthetic_data

logger = logging.getLogger(__name__)

# (collection, field, unique)
INDEXES = (
    ("patients", "mrn", True),
    ("encounters", "patient_mrn", False),
    ("encounters", "encounter_id", True),
    ("claims", "patient_mrn", False),
    ("claims", "claim_id", True),
    ("documents", "doc_id", True),
    ("documents", "patient_mrn", False),
    ("chat_logs", "conversation_id", True),
    ("chat_logs", "patient_mrn", False),
    ("providers", "provider_id", True),
    ("audit_logs", "event_id", True),
)


def _with_string_id(record: Record) -> Record:
    if "_id" in record:
        record["_id"] = str(record["_id"])
    return record


def load_synthetic_data(uri: str, db_name: str, data_dir: str, drop: bool = False) -> Dict[str, int]:
    """Load the synthetic data files into MongoDB. Returns how many records went into each collection."""
    with MongoClient(uri) as client:
        db = client[db_name]
        counts = {}
        for collection, records in read_synthetic_data(data_dir).items():
            if drop:
                db[collection].drop()
            for record in records:
                record["_id"] = ObjectId(record["_id"])
            if records:
                db[collection].insert_many(records)
            counts[collection] = len(records)
        for collection, field, unique in INDEXES:
            db[collection].create_index(field, unique=unique)
        return counts


class MongoStore:
    """Data store backed by MongoDB."""

    name = "mongodb"

    def __init__(self, uri: str, db_name: str, seed_dir: Optional[str] = None):
        self._uri = uri
        self._db_name = db_name
        self._seed_dir = seed_dir  # When set, load the synthetic data if there are no patients
        self._client: Optional[AsyncIOMotorClient] = None

    @property
    def _db(self) -> AsyncIOMotorDatabase:
        if self._client is None:
            raise RuntimeError("Database not connected. Call connect() first.")
        return self._client[self._db_name]

    async def connect(self) -> None:
        self._client = AsyncIOMotorClient(self._uri)
        if self._seed_dir and await self._db.patients.count_documents({}, limit=1) == 0:
            counts = load_synthetic_data(self._uri, self._db_name, self._seed_dir)
            logger.info("Loaded synthetic data into the empty database: %s", counts)
        for collection, field, unique in INDEXES:
            await self._db[collection].create_index(field, unique=unique)

    async def close(self) -> None:
        if self._client is not None:
            self._client.close()
            self._client = None

    async def ping(self) -> Dict[str, Any]:
        start = time.time()
        try:
            await self._db.command("ping")
        except (PyMongoError, RuntimeError) as e:
            return {"success": False, "error": str(e), "latency_ms": 0}
        return {"success": True, "latency_ms": round((time.time() - start) * 1000, 2)}

    async def find(
        self,
        collection: str,
        filters: Optional[Record] = None,
        sort_desc: Optional[str] = None,
        skip: int = 0,
        limit: int = 0,
    ) -> List[Record]:
        cursor = self._db[collection].find(filters or {})
        if sort_desc:
            cursor = cursor.sort(sort_desc, -1)
        cursor = cursor.skip(skip).limit(limit)
        return [_with_string_id(record) async for record in cursor]

    async def find_one(self, collection: str, filters: Record) -> Optional[Record]:
        record = await self._db[collection].find_one(filters)
        return _with_string_id(record) if record else None

    async def count(self, collection: str, filters: Optional[Record] = None) -> int:
        return await self._db[collection].count_documents(filters or {})

    async def insert(self, collection: str, record: Record) -> str:
        result = await self._db[collection].insert_one(dict(record))
        return str(result.inserted_id)
