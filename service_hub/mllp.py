"""Lab messages over MLLP (features/lab_feed/mllp.py). AA means that Kafka has the message."""
import logging
from typing import Any

import asyncpg

from features.lab_feed.hl7 import Hl7Error, Message
from features.lab_feed.ingest import build_ack
from service_hub import intake, records
from service_hub.settings import Settings

logger = logging.getLogger(__name__)


def handler(pool: asyncpg.Pool, broker: Any, settings: Settings):
    """What to do with one message: keep it in the workspace of MLLP, publish it, and answer."""

    async def handle(raw: str) -> str:
        try:
            return await take(raw)
        except Exception as error:  # Its words may hold what the message says, so only its kind is logged
            logger.error("An MLLP message failed: %s", type(error).__name__)
            return build_ack("AE", error="Internal error, send again later")

    async def take(raw: str) -> str:
        try:
            message = Message(raw)
        except Hl7Error as error:
            return build_ack("AR", error=str(error))
        control_id = message.first("MSH").field(10)[:199]
        try:
            pieces = intake.split("hl7", raw, 1)
            async with pool.acquire() as connection, connection.transaction():
                stored = await records.add_file(connection, records.MLLP_WORKSPACE, "hl7", "mllp.hl7", "mllp", raw, pieces, "hub",
                                                settings.HUB_MAX_RECORDS_PER_WORKSPACE)
        except intake.IntakeError as error:
            return build_ack("AR", control_id, str(error), message)
        if not await records.publish(pool, broker, stored["records"]):
            return build_ack("AE", control_id, "The message can't be queued now, send it again later", message)
        return build_ack("AA", control_id, message=message)

    return handle
