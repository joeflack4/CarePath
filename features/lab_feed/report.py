"""Feed health, from the message log."""
from collections import Counter
from typing import Any, Dict, Optional

from features.lab_feed.ingest import MESSAGES
from service_db_api.db.base import DataStore

RECENT_FIELDS = ("control_id", "message_type", "mrn", "received_at", "status", "ack_code", "error")


async def feed_report(store: DataStore, mrn: Optional[str] = None) -> Dict[str, Any]:
    """The whole feed, or only the messages about one patient."""
    log = await store.find(MESSAGES, {"mrn": mrn} if mrn else None, sort_desc="received_at", leave_out=("raw",))
    totals = Counter(entry["status"] for entry in log)
    delays = [entry["delay_s"] for entry in log if entry["delay_s"] is not None]

    hours: Dict[str, Counter] = {}
    for entry in log:
        hours.setdefault(entry["received_at"][:13] + ":00Z", Counter())[entry["status"]] += 1

    reasons: Dict[tuple, Dict[str, Any]] = {}
    for entry in log:  # Newest first, so the first of each reason is the last seen
        if entry["status"] == "error":
            reason = reasons.setdefault((entry["error"], entry["ack_code"]), {
                "reason": entry["error"], "ack_code": entry["ack_code"], "count": 0, "last_seen": entry["received_at"]
            })
            reason["count"] += 1

    return {
        "totals": {"all": len(log), **{status: totals[status] for status in ("processed", "error", "duplicate")}},
        "timing": {
            "average_delay_s": round(sum(delays) / len(delays), 1) if delays else None,
            "longest_delay_s": max(delays, default=None),
            "average_processing_ms": round(sum(e["processing_ms"] for e in log) / len(log), 1) if log else None,
            "last_received": log[0]["received_at"] if log else None,
        },
        "reasons": sorted(reasons.values(), key=lambda r: -r["count"])[:10],
        "hours": [
            {"hour": hour, "processed": c["processed"], "error": c["error"], "duplicate": c["duplicate"]}
            for hour, c in list(hours.items())[:24]
        ],
        "recent": [{key: entry[key] for key in RECENT_FIELDS} for entry in log[:15]],
    }
