"""
How much can one copy of the app take? Asks the chat for a while at a steady pace, then in a burst, and prints a table.

Only for a copy with the mock model and without limits, never the live site:
    docker build -t carepath-load .
    docker run --rm -d --name carepath-load --cpus 1 --memory 512m -p 8156:8080 -e PORT=8080 -e DEFAULT_LLM_MODE=mock -e DATA_STORE=memory \\
        -e TRIAGE_MAX_PER_MINUTE=0 -e TRIAGE_MAX_PER_DAY=0 -e CHAT_MAX_PER_HOUR=0 carepath-load
    python scripts/load_check.py http://localhost:8156 --container carepath-load
"""
import argparse
import asyncio
import statistics
import subprocess
import time
from urllib.parse import urlsplit

import httpx

QUESTION = {"patient_mrn": "MRN1001", "query": "What was my last hemoglobin?"}


def usage(container: str) -> str:
    """CPU and memory of the container just now. A CPU is 100%."""
    if not container:
        return ""
    done = subprocess.run(["docker", "stats", "--no-stream", "--format", "{{.CPUPerc}}, {{.MemUsage}}", container], capture_output=True, text=True)
    return done.stdout.strip().split(" / ")[0]


async def ask(client: httpx.AsyncClient, took: list, failed: list) -> None:
    started = time.perf_counter()
    try:
        answer = await client.post("/api/triage", json=QUESTION)
        (took if answer.status_code == 200 else failed).append(time.perf_counter() - started if answer.status_code == 200 else answer.status_code)
    except httpx.HTTPError as error:
        failed.append(type(error).__name__)


async def stage(client: httpx.AsyncClient, name: str, per_second: float, seconds: float, container: str) -> None:
    """Start so many questions a second, whether or not the earlier ones have been answered, as visitors would."""
    took, failed, tasks, began = [], [], [], time.perf_counter()
    look = asyncio.create_task(asyncio.to_thread(lambda: (time.sleep(seconds / 2), usage(container))[1]))
    for n in range(round(per_second * seconds)):
        await asyncio.sleep(max(0.0, began + n / per_second - time.perf_counter()))
        tasks.append(asyncio.create_task(ask(client, took, failed)))
    await asyncio.gather(*tasks)
    lasted = time.perf_counter() - began
    p = statistics.quantiles(took, n=100) if len(took) > 1 else [0] * 99
    print(f"| {name} | {len(tasks)} | {len(failed)} {sorted(set(map(str, failed))) if failed else ''} | {len(took) / lasted:.0f} | "
          f"{p[49] * 1000:.0f} ms | {p[94] * 1000:.0f} ms | {p[98] * 1000:.0f} ms | {await look} |")


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("url")
    parser.add_argument("--container", default="", help="to see its CPU and memory with docker stats")
    args = parser.parse_args()
    if urlsplit(args.url).hostname not in ("localhost", "127.0.0.1"):
        parser.error("Only a copy on this computer")
    async with httpx.AsyncClient(base_url=args.url, timeout=60, limits=httpx.Limits(max_connections=1000)) as client:
        (await client.post("/api/auth/login", json={"role": "admin"})).raise_for_status()
        print("| Stage | Questions | Failed | Answered per second | Median | 95% within | 99% within | CPU, memory halfway |\n|---|---|---|---|---|---|---|---|")
        await stage(client, "Before: 1 a second", 1, 6, args.container)
        for rate in (5, 10, 20, 40):
            await stage(client, f"Steady: {rate} a second", rate, 8, args.container)
        await stage(client, "Burst: 200 at once", 2000, 0.1, args.container)
        await stage(client, "After: 1 a second", 1, 6, args.container)


if __name__ == "__main__":
    asyncio.run(main())
