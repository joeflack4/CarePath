"""Load synthetic data from JSONL files into MongoDB. Run from the repo root."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from pymongo.errors import PyMongoError  # noqa: E402

from service_db_api.config import settings  # noqa: E402
from service_db_api.db.mongo import load_synthetic_data  # noqa: E402

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Load synthetic data into MongoDB")
    parser.add_argument("--drop", action="store_true", help="Drop collections before loading")
    parser.add_argument("--uri", default=settings.MONGODB_URI, help="MongoDB URI")
    parser.add_argument("--db", default=settings.MONGODB_DB_NAME, help="Database name")
    args = parser.parse_args()

    try:
        counts = load_synthetic_data(args.uri, args.db, settings.SYNTHETIC_DATA_DIR, drop=args.drop)
    except PyMongoError as e:
        sys.exit(f"Failed to load data into MongoDB: {e}")
    for collection, count in counts.items():
        print(f"Loaded {count} records into {collection}")
