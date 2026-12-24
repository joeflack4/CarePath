"""Finds the lab's message behind a result that a patient misses."""
import re
from typing import Any, Dict, Optional

from features.agents.wording import NAMES
from features.lab_feed.hl7 import Hl7Error, Message
from features.lab_feed.ingest import MESSAGES
from service_db_api.db.base import DataStore


def _mentions(raw: str, test: str) -> bool:
    """Does the message have a result with a name of this test?"""
    try:
        message = Message(raw)
    except Hl7Error:
        return False
    return any(re.search(NAMES[test], message.component(obx.field(3), 2).lower()) for obx in message.all("OBX"))


async def rejected_message(store: DataStore, mrn: str, test: Optional[str]) -> Optional[Dict[str, Any]]:
    """The newest one for this patient that never went through, with the test in it if one is named."""
    found = await store.find(MESSAGES, {"mrn": mrn}, sort_desc="received_at", limit=200)
    went_through = {m["control_id"] for m in found if m["status"] == "processed"}
    return next((m for m in found if m["status"] == "error" and m["order_number"] and m["control_id"] not in went_through
                 and (test is None or _mentions(m["raw"], test))), None)
