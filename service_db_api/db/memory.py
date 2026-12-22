"""In-memory data store, loaded from the synthetic data files at startup."""
import copy
import uuid
from collections import defaultdict
from typing import Any, Dict, List, Optional, Sequence

from service_db_api.db.base import INDEXES, DuplicateRecordError, Record
from service_db_api.db.seed import read_synthetic_data

UNIQUE_FIELDS: Dict[str, List[str]] = defaultdict(list)
for _collection, _field, _unique in INDEXES:
    if _unique:
        UNIQUE_FIELDS[_collection].append(_field)


class MemoryStore:
    """Keeps everything in this process. Changes are lost on restart."""

    name = "memory"

    def __init__(self, data_dir: str, max_chat_logs: int = 200):
        self._data_dir = data_dir
        self._max_chat_logs = max_chat_logs
        self._data: Dict[str, List[Record]] = defaultdict(list)

    async def connect(self) -> None:
        self._data = defaultdict(list, read_synthetic_data(self._data_dir))

    async def close(self) -> None:
        pass

    async def ping(self) -> Dict[str, Any]:
        return {"success": True, "latency_ms": 0}

    def _matching(self, collection: str, filters: Optional[Record]) -> List[Record]:
        wanted = (filters or {}).items()
        return [r for r in self._data[collection] if all(r.get(k) == v for k, v in wanted)]

    async def find(
        self,
        collection: str,
        filters: Optional[Record] = None,
        sort_desc: Optional[str] = None,
        skip: int = 0,
        limit: int = 0,
        leave_out: Sequence[str] = (),
    ) -> List[Record]:
        records = self._matching(collection, filters)
        if sort_desc:
            records = sorted(records, key=lambda r: r.get(sort_desc) or "", reverse=True)
        end = skip + limit if limit else None
        return copy.deepcopy([{k: v for k, v in r.items() if k not in leave_out} for r in records[skip:end]])

    async def find_one(self, collection: str, filters: Record) -> Optional[Record]:
        records = await self.find(collection, filters, limit=1)
        return records[0] if records else None

    async def count(self, collection: str, filters: Optional[Record] = None) -> int:
        return len(self._matching(collection, filters))

    async def insert(self, collection: str, record: Record) -> str:
        for field in UNIQUE_FIELDS.get(collection, ()):
            if field in record and self._matching(collection, {field: record[field]}):
                raise DuplicateRecordError(f"{collection}.{field} {record[field]!r} is already taken")
        new_id = uuid.uuid4().hex[:24]
        records = self._data[collection]
        records.append({**copy.deepcopy(record), "_id": new_id})
        if collection == "chat_logs" and len(records) > self._max_chat_logs:
            del records[: len(records) - self._max_chat_logs]
        return new_id

    # Neither method below awaits anything, so no other task can run halfway through
    async def update_one(self, collection: str, filters: Record, changes: Record) -> Optional[Record]:
        records = self._matching(collection, filters)
        if not records:
            return None
        records[0].update(copy.deepcopy(changes))
        return copy.deepcopy(records[0])

    async def delete_one(self, collection: str, filters: Record) -> Optional[Record]:
        for index, record in enumerate(self._data[collection]):
            if all(record.get(k) == v for k, v in filters.items()):
                return self._data[collection].pop(index)
        return None
