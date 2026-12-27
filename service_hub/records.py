"""
What happens to records and their resources in the database.

Whoever changes resources or deletes records holds the workspace's lock, taken before any row. A resource's content
is what the loaded records that gave it say, in the order they were loaded, so it can be made again without one of them.
"""
import asyncio
import hashlib
import json
import uuid
from typing import Any, Dict, Iterable, List, Optional, Sequence

import asyncpg

from service_hub import fhir, intake, kafka
from service_hub.db import event

FINISHED = ("loaded", "rejected", "duplicate", "replayed", "dismissed")
MLLP_WORKSPACE = "mllp".ljust(32, "0")


async def lock_workspace(connection: asyncpg.Connection, workspace: str) -> None:
    await connection.execute("SELECT pg_advisory_xact_lock(hashtext('hub:' || $1))", workspace)


def _mrn(resource: Dict[str, Any]) -> str:
    if resource["resourceType"] == "Patient":
        return resource["id"]
    reference = resource.get("subject") or resource.get("beneficiary") or resource.get("patient")
    return reference["reference"].removeprefix("Patient/")


async def put(connection: asyncpg.Connection, workspace: str, resource: Dict[str, Any], record_id: Any, version: Optional[int] = None) -> None:
    """Add a resource, or take the place of the one with its id."""
    number = version or 1 + (await connection.fetchval(
        "SELECT version FROM hub.fhir_resources WHERE workspace = $1 AND resource_type = $2 AND id = $3",
        workspace, resource["resourceType"], resource["id"]) or 0)
    if "meta" in resource:
        resource = {**resource, "meta": {"versionId": str(number)}}
    await connection.execute(
        "INSERT INTO hub.fhir_resources (workspace, resource_type, id, patient_mrn, resource, record_id, version) "
        "VALUES ($1, $2, $3, $4, $5, $6, $7) ON CONFLICT (workspace, resource_type, id) DO UPDATE "
        "SET patient_mrn = $4, resource = $5, record_id = $6, version = $7, updated_at = now()",
        workspace, resource["resourceType"], resource["id"], _mrn(resource), resource, record_id, number)


async def ensure_workspace(connection: asyncpg.Connection, workspace: str) -> None:
    """CarePath's five synthetic children, with no record behind them."""
    for mrn, resource in fhir.seeded().items():
        await connection.execute(
            "INSERT INTO hub.fhir_resources (workspace, resource_type, id, patient_mrn, resource) VALUES ($1, 'Patient', $2, $2, $3) "
            "ON CONFLICT DO NOTHING", workspace, mrn, resource)


async def rebuild(connection: asyncpg.Connection, workspace: str, resource_type: str, resource_id: str, without: Sequence[Any]) -> bool:
    """Make one resource again from the loaded records other than `without`. False if none of them, nor CarePath, gives it."""
    givers = await connection.fetch(
        "SELECT r.id, r.kind, r.resources FROM hub.records r "
        "JOIN LATERAL (SELECT min(e.id) AS step FROM hub.events e WHERE e.record_id = r.id AND e.what = 'loaded') l ON true "
        "WHERE r.workspace = $1 AND r.status = 'loaded' AND NOT r.id = ANY($2::uuid[]) AND r.resources @> $3 ORDER BY l.step",
        workspace, list(without), [{"resourceType": resource_type, "id": resource_id}])
    content = fhir.seeded().get(resource_id) if resource_type == "Patient" else None
    owner, version = None, 0
    for giver in givers:
        if resource_type == "Patient" and giver["kind"] == "hl7" and content:
            continue  # A lab message only adds a patient who isn't known yet
        content = next(r for r in giver["resources"] if r["resourceType"] == resource_type and r["id"] == resource_id)
        owner, version = giver["id"], version + 1
    if content:
        await put(connection, workspace, content, owner, max(version, 1))
    return bool(content)


async def take_out(connection: asyncpg.Connection, record: asyncpg.Record) -> None:
    """
    Undo what loading a record did: its resources go back to what they were without it. If it had taken another
    record's key, that one has it again. The caller first changes the record's status, in the same transaction.
    `record` is its row from before that.
    """
    held = await connection.fetch("SELECT resource_type, id FROM hub.fhir_resources WHERE record_id = $1", record["id"])
    for row in held:
        if not await rebuild(connection, record["workspace"], row["resource_type"], row["id"], [record["id"]]):
            await connection.execute("DELETE FROM hub.fhir_resources WHERE workspace = $1 AND resource_type = $2 AND id = $3",
                                     record["workspace"], row["resource_type"], row["id"])
    for earlier in await connection.fetch("SELECT id FROM hub.records WHERE replaced_by = $1 AND status = 'loaded'", record["id"]):
        if record["replaced_by"]:  # Something newer still stands: the earlier one now gave way to that
            await connection.execute("UPDATE hub.records SET replaced_by = $2 WHERE id = $1", earlier["id"], record["replaced_by"])
        else:
            await connection.execute("UPDATE hub.records SET replaced_by = NULL, record_key = $2, updated_at = now() WHERE id = $1",
                                     earlier["id"], record["record_key"])
            await event(connection, earlier["id"], "loaded", "hub", {"restored": True})
    await connection.execute("UPDATE hub.records SET replaced_by = NULL WHERE id = $1", record["id"])


async def forget(connection: asyncpg.Connection, workspace: str, ids: Sequence[Any]) -> None:
    """Delete old records and what only they gave. A patient that another's data is about stays."""
    held = await connection.fetch("SELECT resource_type, id, patient_mrn FROM hub.fhir_resources WHERE record_id = ANY($1::uuid[])", list(ids))
    for row in sorted(held, key=lambda row: row["resource_type"] == "Patient"):  # Patients last: then it's clear who still needs them
        key = (workspace, row["resource_type"], row["id"])
        if await rebuild(connection, *key, ids):
            continue
        needed = row["resource_type"] == "Patient" and await connection.fetchval(
            "SELECT EXISTS (SELECT 1 FROM hub.fhir_resources WHERE workspace = $1 AND patient_mrn = $2 AND resource_type <> 'Patient' "
            "AND record_id IS NOT NULL AND NOT record_id = ANY($3::uuid[]))", workspace, row["patient_mrn"], list(ids))
        await connection.execute(
            "UPDATE hub.fhir_resources SET record_id = NULL WHERE workspace = $1 AND resource_type = $2 AND id = $3" if needed else
            "DELETE FROM hub.fhir_resources WHERE workspace = $1 AND resource_type = $2 AND id = $3", *key)
    await connection.execute("DELETE FROM hub.records WHERE id = ANY($1::uuid[])", list(ids))
    await connection.execute("DELETE FROM hub.files f WHERE f.workspace = $1 AND NOT EXISTS (SELECT 1 FROM hub.records r WHERE r.file_id = f.id)",
                             workspace)


async def trim(connection: asyncpg.Connection, workspace: str, most: int) -> None:
    """Keep a workspace within its limit: the oldest finished records go first."""
    over = await connection.fetchval("SELECT count(*) FROM hub.records WHERE workspace = $1", workspace) - most
    if over <= 0:
        return
    old = [r["id"] for r in await connection.fetch(
        "SELECT id FROM hub.records WHERE workspace = $1 AND status = ANY($2::text[]) ORDER BY received_at, line LIMIT $3",
        workspace, list(FINISHED), over)]
    if len(old) < over:
        raise intake.IntakeError(429, "Too many records are still waiting. Try again when they've been processed")
    await forget(connection, workspace, old)


async def add_file(
    connection: asyncpg.Connection, workspace: str, kind: str, name: str, origin: str, text: str, pieces: List[str], who: str,
    most: int,
) -> Dict[str, Any]:
    """Store a file and its records as `received`. Call it in a transaction; publish after it."""
    await lock_workspace(connection, workspace)
    await ensure_workspace(connection, workspace)
    file_id, ids = uuid.uuid4(), [uuid.uuid4() for _ in pieces]
    encoded = intake.clean(text).encode()
    await trim_room(connection, workspace, most - len(pieces))  # First, as it also deletes files with no records
    await connection.execute("INSERT INTO hub.files (id, workspace, kind, name, origin, size, sha256) VALUES ($1, $2, $3, $4, $5, $6, $7)",
                             file_id, workspace, kind, name, origin, len(encoded), hashlib.sha256(encoded).hexdigest())
    for line, (record_id, raw) in enumerate(zip(ids, pieces), 1):
        await connection.execute("INSERT INTO hub.records (id, workspace, kind, file_id, line, raw, status, topic) "
                                 "VALUES ($1, $2, $3, $4, $5, $6, 'received', $7)",
                                 record_id, workspace, kind, file_id, line, raw, kafka.TOPICS[kind])
        await event(connection, record_id, "received", who)
    return {"file_id": str(file_id), "kind": kind, "records": [str(i) for i in ids]}


async def trim_room(connection: asyncpg.Connection, workspace: str, keep: int) -> None:
    """Make room before adding: at most `keep` of the records there now stay."""
    if keep < 0:
        raise intake.IntakeError(413, "The file has more records than a workspace can hold")
    await trim(connection, workspace, keep)


async def publish(pool: asyncpg.Pool, broker: Any, ids: Iterable[Any]) -> int:
    """Send the records that are still `received` to their topics. Gives how many Kafka confirmed."""
    rows = await pool.fetch(
        "SELECT id, workspace, kind, file_id, line, attempt, replay_of, received_at, raw FROM hub.records "
        "WHERE id = ANY($1::uuid[]) AND status = 'received' ORDER BY received_at, line", [uuid.UUID(str(i)) for i in ids])
    sent = 0
    for kind, topic in kafka.TOPICS.items():
        batch = [row for row in rows if row["kind"] == kind]
        if not batch:
            continue
        messages = []
        for row in batch:
            value = {
                "record_id": str(row["id"]), "workspace": row["workspace"], "kind": kind, "file_id": str(row["file_id"]),
                "line": row["line"], "attempt": row["attempt"], "replay_of": str(row["replay_of"]) if row["replay_of"] else None,
                "received_at": row["received_at"].isoformat(), "raw": row["raw"],
            }
            key = f"{row['workspace']}:{intake.patient_of(kind, row['raw']) or row['id']}"
            messages.append((key, json.dumps(value, ensure_ascii=False).encode()))
        places = await asyncio.to_thread(broker.publish, topic, messages)
        for row, place in zip(batch, places):
            if not place:
                continue
            sent += 1
            async with pool.acquire() as connection, connection.transaction():
                changed = await connection.fetchval(
                    'UPDATE hub.records SET status = \'queued\', partition = $2, "offset" = $3, updated_at = now() '
                    "WHERE id = $1 AND status = 'received' RETURNING id", row["id"], *place)
                if changed:  # A quick consumer may have taken it on already
                    await event(connection, row["id"], "queued", "hub")
    return sent


async def publish_waiting(pool: asyncpg.Pool, broker: Any, older_than: float = 10) -> int:
    """The records that couldn't be published when they came in."""
    rows = await pool.fetch("SELECT id FROM hub.records WHERE status = 'received' AND updated_at <= now() - make_interval(secs => $1) "
                            "ORDER BY received_at, line LIMIT 200", float(older_than))
    return await publish(pool, broker, [row["id"] for row in rows]) if rows else 0


async def requeue(pool: asyncpg.Pool) -> None:
    """Kafka starts empty: what was on its way is sent again, and what was running has stopped."""
    async with pool.acquire() as connection, connection.transaction():
        rows = await connection.fetch(
            "UPDATE hub.records SET status = 'received', partition = NULL, \"offset\" = NULL, updated_at = now() - interval '1 hour' "
            "WHERE status IN ('queued', 'consumed', 'valid', 'mapped') RETURNING id")
        for row in rows:
            await event(connection, row["id"], "received", "hub", {"queued_again": True})
        await connection.execute("UPDATE hub.runs SET status = 'failed', finished_at = now() WHERE status = 'running'")


async def delete_unused(pool: asyncpg.Pool, days: int) -> None:
    """Delete the workspaces that nothing has happened in for `days` days, and old runs."""
    old = await pool.fetch(
        "WITH seen AS (SELECT workspace, received_at AS at FROM hub.files "
        "UNION ALL SELECT workspace, updated_at FROM hub.records UNION ALL SELECT workspace, updated_at FROM hub.fhir_resources) "
        "SELECT workspace FROM seen GROUP BY workspace HAVING max(at) < now() - make_interval(days => $1)", days)
    for row in old:
        async with pool.acquire() as connection, connection.transaction():
            await lock_workspace(connection, row["workspace"])
            for table in ("fhir_resources", "records", "files"):
                await connection.execute(f"DELETE FROM hub.{table} WHERE workspace = $1", row["workspace"])
    await pool.execute("DELETE FROM hub.runs WHERE started_at < now() - make_interval(days => $1)", days)
    await pool.execute("UPDATE hub.runs SET status = 'failed', finished_at = now() WHERE status = 'running' AND started_at < now() - interval '1 hour'")
