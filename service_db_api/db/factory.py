"""Creates the data store chosen by DATA_STORE."""
from service_db_api.config import Settings
from service_db_api.db.base import DataStore


def create_store(settings: Settings) -> DataStore:
    if settings.DATA_STORE == "memory":
        from service_db_api.db.memory import MemoryStore

        return MemoryStore(settings.SYNTHETIC_DATA_DIR, settings.MEMORY_MAX_CHAT_LOGS)

    from service_db_api.db.mongo import MongoStore

    seed_dir = settings.SYNTHETIC_DATA_DIR if settings.MONGODB_SEED_IF_EMPTY else None
    mongo = MongoStore(settings.MONGODB_URI, settings.MONGODB_DB_NAME, seed_dir, settings.MONGODB_REFRESH_DAYS,
                       settings.MONGODB_CHAT_LOG_DAYS)
    if not settings.FALL_BACK_TO_MEMORY:
        return mongo
    from service_db_api.db.fallback import StoreOrMemory
    from service_db_api.db.memory import MemoryStore

    return StoreOrMemory(mongo, MemoryStore(settings.SYNTHETIC_DATA_DIR, settings.MEMORY_MAX_CHAT_LOGS))
