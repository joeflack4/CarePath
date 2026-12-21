"""Reads the synthetic data files."""
import json
from pathlib import Path
from typing import Any, Dict, List

COLLECTIONS = ("patients", "encounters", "claims", "documents", "chat_logs", "providers", "audit_logs")


def read_synthetic_data(data_dir: str) -> Dict[str, List[Dict[str, Any]]]:
    """Return the records of each collection, with "_id" as a string."""
    data = {}
    for collection in COLLECTIONS:
        path = Path(data_dir) / f"{collection}.jsonl"
        records = [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
        for record in records:
            if isinstance(record.get("_id"), dict):
                record["_id"] = record["_id"]["$oid"]
        data[collection] = records
    return data
