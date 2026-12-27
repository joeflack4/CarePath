"""
The worker: `python -m service_agents.worker`. It runs the workflows and their calls of the model and the tools.

A tiny HTTP server on port 8004 is for Kubernetes: /api/health always answers, /api/ready only once it takes work.
"""
import asyncio
import logging
import os
import signal
from datetime import timedelta

from temporalio.worker import Worker

from service_agents import temporal_client as temporal
from service_agents.activities import Activities, make_model
from service_agents.config import Settings
from service_agents.workflow import CaseWorkflow

logger = logging.getLogger("service_agents.worker")
HEALTH_PORT = int(os.environ.get("WORKER_HEALTH_PORT", "8004"))
AGAIN = 3  # Seconds between tries to reach Temporal


async def health_server(state: dict) -> asyncio.AbstractServer:
    async def answer(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            line = await asyncio.wait_for(reader.readline(), 5)
            status = "503 Service Unavailable" if b"/ready" in line and not state["ready"] else "200 OK"
            writer.write(f"HTTP/1.1 {status}\r\nContent-Length: 0\r\nConnection: close\r\n\r\n".encode())
            await writer.drain()
        except (OSError, TimeoutError):
            pass
        finally:
            writer.close()
    return await asyncio.start_server(answer, "0.0.0.0", HEALTH_PORT)


async def work(settings: Settings, stopping: asyncio.Event, state: dict) -> None:
    """Connect, make the namespace if it's missing, and take work until told to stop. A server that's gone is waited for."""
    activities = Activities(settings, make_model(settings))
    try:
        while not stopping.is_set():
            try:
                client = await temporal.connect(settings.TEMPORAL_ADDRESS, settings.TEMPORAL_NAMESPACE)
                await temporal.ensure_namespace(client)
                worker = Worker(client, task_queue=settings.TASK_QUEUE, workflows=[CaseWorkflow],
                                activities=[activities.ask_model, activities.call_tool], graceful_shutdown_timeout=timedelta(seconds=20))
                running, told = asyncio.create_task(worker.run()), asyncio.create_task(stopping.wait())
                await asyncio.wait({running}, timeout=1)  # It first asks the server about the namespace
                if not running.done():
                    state["ready"] = True
                    logger.info("Working on %s in namespace %s", settings.TASK_QUEUE, settings.TEMPORAL_NAMESPACE)
                    await asyncio.wait({running, told}, return_when=asyncio.FIRST_COMPLETED)
                told.cancel()
                if not running.done():
                    await worker.shutdown()
                await running
            except Exception as error:  # Such as a server that isn't up, or a namespace that the server doesn't know yet
                logger.warning("Temporal isn't ready (%s). Trying again", type(error).__name__)
                try:
                    await asyncio.wait_for(stopping.wait(), AGAIN)
                except TimeoutError:
                    pass
            finally:
                state["ready"] = False
    finally:
        await activities.close()


async def main() -> None:
    logging.basicConfig(level=logging.INFO)
    logging.getLogger("httpx").setLevel(logging.WARNING)
    settings, stopping, state = Settings(), asyncio.Event(), {"ready": False}
    loop = asyncio.get_running_loop()
    for number in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(number, stopping.set)
    server = await health_server(state)
    try:
        await work(settings, stopping, state)
    finally:
        server.close()
    logger.info("Stopped")


if __name__ == "__main__":
    asyncio.run(main())
