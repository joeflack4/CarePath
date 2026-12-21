"""MLLP: HL7 messages over TCP, each framed as <VT> message <FS><CR>."""
import asyncio
import logging
from contextlib import asynccontextmanager
from typing import Awaitable, Callable, Iterable, List

from features.lab_feed.ingest import build_ack

logger = logging.getLogger(__name__)

START, END = b"\x0b", b"\x1c\r"
MAX_MESSAGE_BYTES = 256 * 1024
IDLE_SECONDS = 300
HOST = "127.0.0.1"  # Never anything else: MLLP has no sign-in and no encryption


def frame(message: str) -> bytes:
    return START + message.encode() + END


async def _serve(reader: asyncio.StreamReader, writer: asyncio.StreamWriter, handle, max_bytes: int) -> None:
    buffer = b""
    while chunk := await asyncio.wait_for(reader.read(65536), IDLE_SECONDS):
        buffer += chunk
        while True:
            start = buffer.find(START)
            if start < 0:
                buffer = b""  # Nothing outside a frame counts
                break
            end = buffer.find(END, start + 1)
            if (end if end >= 0 else len(buffer)) - start - 1 > max_bytes:
                logger.warning("MLLP message over %s bytes: connection closed", max_bytes)
                writer.write(frame(build_ack("AR", error="Message is too large")))
                await writer.drain()
                return
            if end < 0:
                buffer = buffer[start:]
                break
            raw, buffer = buffer[start + 1:end], buffer[end + len(END):]
            try:
                ack = await handle(raw.decode("utf-8", errors="replace"))
            except Exception:
                logger.exception("MLLP message failed")
                ack = build_ack("AE", error="Internal error, send again later")
            writer.write(frame(ack))
            await writer.drain()


@asynccontextmanager
async def listen(handle: Callable[[str], Awaitable[str]], port: int, max_bytes: int = MAX_MESSAGE_BYTES):
    """Listen on this computer only, and give the port in use. `handle` gets a message and returns its answer."""
    connections = set()

    async def connected(reader, writer):
        connections.add(asyncio.current_task())
        try:
            await _serve(reader, writer, handle, max_bytes)
        except (asyncio.TimeoutError, ConnectionError):
            pass
        finally:
            connections.discard(asyncio.current_task())
            writer.close()

    try:
        server = await asyncio.start_server(connected, HOST, port)
    except OSError:
        # Another copy on this computer has it. The app's own messages can use any port.
        server = await asyncio.start_server(connected, HOST, 0)
        logger.warning("MLLP port %s is taken. Using %s", port, server.sockets[0].getsockname()[1])
    try:
        yield server.sockets[0].getsockname()[1]
    finally:
        server.close()
        for task in list(connections):
            task.cancel()
        await asyncio.gather(*connections, return_exceptions=True)


async def send(port: int, messages: Iterable[str], pause: float = 0) -> List[str]:
    """Send messages one at a time over one connection, waiting for each answer. Returns the answers."""
    reader, writer = await asyncio.open_connection(HOST, port)
    answers = []
    try:
        for message in messages:
            if answers and pause:
                await asyncio.sleep(pause)
            writer.write(frame(message))
            await writer.drain()
            answer = await asyncio.wait_for(reader.readuntil(END), 30)
            answers.append(answer.removeprefix(START).removesuffix(END).decode())
    finally:
        writer.close()
    return answers
