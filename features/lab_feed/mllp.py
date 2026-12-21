"""MLLP, the framing HL7 v2 uses over TCP: <VT> message <FS><CR>."""
import asyncio
import logging
import sqlite3

from features.lab_feed.ingest import build_ack, process_message

logger = logging.getLogger(__name__)

HOST = "127.0.0.1"  # Never reachable from outside: MLLP has no sign-in
START, END = b"\x0b", b"\x1c\r"
MAX_MESSAGE_BYTES = 100_000


def frame(message: str) -> bytes:
    return START + message.encode() + END


async def _read(reader: asyncio.StreamReader) -> str:
    """The next message, whether it came in several packets or shared one."""
    data = await reader.readuntil(END)
    return data.partition(START)[2].removesuffix(END).decode(errors="replace")


async def listen(db: sqlite3.Connection, port: int) -> asyncio.Server:
    """Store every message that arrives, and acknowledge it."""

    async def serve(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            while True:
                message = await _read(reader)
                try:
                    ack = process_message(db, message)
                except Exception:
                    logger.exception("Could not process a message")
                    ack = build_ack("AE", error="Internal error, retry later")
                writer.write(frame(ack))
                await writer.drain()
        except asyncio.LimitOverrunError:
            logger.warning("Closed a connection that sent more than %s bytes in one message", MAX_MESSAGE_BYTES)
        except (asyncio.IncompleteReadError, ConnectionError):
            pass  # The sender hung up
        finally:
            writer.close()

    return await asyncio.start_server(serve, HOST, port, limit=MAX_MESSAGE_BYTES)


async def send(port: int, messages: list[str]) -> list[str]:
    """Send messages one at a time, like a lab system, and return the acknowledgements."""
    reader, writer = await asyncio.open_connection(HOST, port)
    try:
        acks = []
        for message in messages:
            writer.write(frame(message))
            await writer.drain()
            acks.append(await asyncio.wait_for(_read(reader), timeout=10))
        return acks
    finally:
        writer.close()
