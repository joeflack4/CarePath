"""Health check endpoints."""
from fastapi import APIRouter, Depends

from service_db_api.db.base import DataStore, get_store

router = APIRouter()


@router.get("/health")
async def health():
    """Health check endpoint."""
    return {
        "status": "ok",
        "service": "db-api",
        "version": "0.1.0"
    }


@router.get("/health/db")
async def health_db(store: DataStore = Depends(get_store)):
    """Database connectivity health check."""
    ping_result = await store.ping()
    return {
        "status": "ok" if ping_result["success"] else "error",
        "service": "db-api",
        "database": store.name,
        "connected": ping_result["success"],
        "latency_ms": ping_result.get("latency_ms", 0),
        "error": ping_result.get("error")
    }
