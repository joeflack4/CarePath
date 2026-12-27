"""
What dbt found. A record in a failing test's rows is taken out again and rejected with the test's sentence. A test
that only warns adds a warning. Every test is kept in hub.checks: round 1 before the quarantine, round 2 after it.
"""
import json
import logging
import re
import uuid
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List, NamedTuple, Optional, Tuple

import asyncpg

from service_hub import records
from service_hub.db import event

logger = logging.getLogger(__name__)
FAILURES = "hub_dbt_failures"


class Test(NamedTuple):
    name: str
    words: str
    status: str  # pass, warn or fail
    failures: int
    warns: bool  # Its severity: it adds a warning rather than rejecting
    table: str


def results(target: str) -> Tuple[str, List[Test]]:
    """The command dbt last ran ("build" or "test") and its tests."""
    folder = Path(target)
    run = json.loads((folder / "run_results.json").read_text(encoding="utf-8"))
    nodes = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))["nodes"]
    tests = []
    for result in run["results"]:
        node = nodes.get(result["unique_id"], {})
        if node.get("resource_type") != "test" or result["status"] == "skipped":
            continue
        warns = str(node.get("config", {}).get("severity", "")).lower() == "warn"
        status = {"pass": "pass", "warn": "warn"}.get(result["status"], "fail")
        name = node["name"]
        words = " ".join((node.get("description") or name).split())
        tests.append(Test(name, words, status, int(result.get("failures") or 0), warns, node.get("alias") or name))
    return run.get("args", {}).get("which", "build"), tests


async def save(connection: asyncpg.Connection, run: str, number: int, tests: List[Test]) -> None:
    for test in tests:
        await connection.execute(
            "INSERT INTO hub.checks (run_id, round, name, words, status, failures) VALUES ($1, $2, $3, $4, $5, $6) "
            "ON CONFLICT (run_id, round, name) DO UPDATE SET words = $4, status = $5, failures = $6, at = now()",
            run, number, test.name, test.words, test.status, test.failures)


async def _failing(pool: asyncpg.Pool, test: Test) -> List[uuid.UUID]:
    if not re.fullmatch(r"[A-Za-z0-9_]{1,63}", test.table):
        raise ValueError("A dbt test has a table name that isn't allowed")
    rows = await pool.fetch(f'SELECT DISTINCT record_id::text AS id FROM "{FAILURES}"."{test.table}" WHERE record_id IS NOT NULL')
    return [uuid.UUID(row["id"]) for row in rows]


async def quarantine(pool: asyncpg.Pool, run: str, target: str) -> Counter:
    command, tests = results(target)
    counts: Counter = Counter()
    rejected: Dict[uuid.UUID, List[Dict[str, str]]] = {}
    warned: Dict[str, Tuple[str, List[uuid.UUID]]] = {}
    for test in tests:
        found = await _failing(pool, test) if test.status != "pass" and test.failures else []
        if test.warns:
            warned[test.name] = (test.words, found)
        else:
            for record_id in found:
                rejected.setdefault(record_id, []).append({"where": test.name, "text": test.words})

    async with pool.acquire() as connection, connection.transaction():
        await save(connection, run, 1 if command == "build" else 2, tests)  # A second quarantine comes after `dbt test`

    # The newest first, so that a chain of updates unwinds in order
    order = await pool.fetch("SELECT id, workspace FROM hub.records WHERE id = ANY($1::uuid[]) ORDER BY received_at DESC, line DESC",
                             list(rejected))
    for row in order:
        async with pool.acquire() as connection, connection.transaction():
            await records.lock_workspace(connection, row["workspace"])
            record = await connection.fetchrow("SELECT * FROM hub.records WHERE id = $1 AND status = 'loaded' FOR UPDATE", row["id"])
            if not record:
                continue
            reasons = rejected[row["id"]]
            await connection.execute(  # First, so that another record can take the key back
                "UPDATE hub.records SET status = 'rejected', rejected_by = 'dbt', reasons = $2, run_id = $3, updated_at = now() WHERE id = $1",
                row["id"], reasons, run)
            await records.take_out(connection, record)
            await event(connection, row["id"], "rejected", "dbt", {"reasons": reasons})
            await connection.execute(
                "UPDATE hub.runs SET counts = jsonb_set(counts, '{rejected}', to_jsonb(coalesce((counts->>'rejected')::int, 0) + 1)) "
                "WHERE id = $1", run)
            counts["rejected"] += 1

    for name, (words, ids) in warned.items():
        async with pool.acquire() as connection, connection.transaction():
            warning = [{"where": name, "text": words}]
            # What no longer fails loses the warning
            await connection.execute(
                "UPDATE hub.records SET warnings = coalesce((SELECT jsonb_agg(w) FROM jsonb_array_elements(warnings) w "
                "WHERE w->>'where' <> $1), '[]') WHERE warnings @> $2 AND NOT id = ANY($3::uuid[])", name, [{"where": name}], ids)
            added = await connection.fetch(
                "UPDATE hub.records SET warnings = warnings || $2::jsonb WHERE id = ANY($1::uuid[]) AND status = 'loaded' "
                "AND NOT warnings @> $3 RETURNING id", ids, warning, [{"where": name}])
            if added:
                await connection.execute(
                    "UPDATE hub.runs SET counts = jsonb_set(counts, '{warned}', to_jsonb(coalesce((counts->>'warned')::int, 0) + $2::int)) "
                    "WHERE id = $1", run, len(added))
                counts["warned"] += len(added)
    return counts


async def after(pool: asyncpg.Pool, run: str, target: str) -> None:
    """At the end of a data_checks run: keep what `dbt test` said after the quarantine."""
    if not await pool.fetchval("SELECT EXISTS (SELECT 1 FROM hub.checks WHERE run_id = $1)", run):
        return
    try:
        command, tests = results(target)
    except (OSError, ValueError, KeyError):
        logger.warning("dbt's results can't be read, so the second round of checks isn't kept")
        return
    if command == "test":
        async with pool.acquire() as connection, connection.transaction():
            await save(connection, run, 2, tests)
