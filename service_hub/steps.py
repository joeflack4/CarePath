"""
The steps that Airflow runs: python -m service_hub.steps <step> --run <run id> [--kind <kind>].

Each changes a record only from the status before it, one transaction for each record, so a step is safe to run twice.
The last line on stdout is JSON with the counts of this run of the step.
"""
import argparse
import asyncio
import hashlib
import json
import logging
import sys
import traceback
import uuid
from collections import Counter
from typing import Any, Dict, List, Optional

import asyncpg

from carepath_common.log_privacy import PrivateFormatter
from service_hub import eligibility, fhir, hl7, intake, kafka, quarantine, records, x12
from service_hub.db import connect, event
from service_hub.settings import Settings

logger = logging.getLogger("service_hub.steps")
DAGS = {"hl7": "hl7_results", "eligibility": "eligibility", "claim": "claims", None: "data_checks"}
BATCH = 500


async def start_run(connection: asyncpg.Connection, run: str, dag: str, kind: Optional[str], step: str) -> None:
    await connection.execute(
        "INSERT INTO hub.runs (id, dag, kind, status, step) VALUES ($1, $2, $3, 'running', $4) "
        "ON CONFLICT (id) DO UPDATE SET step = $4, status = 'running', finished_at = NULL", run, dag, kind, step)


async def count(connection: asyncpg.Connection, run: str, name: str, number: int = 1) -> None:
    await connection.execute(
        "UPDATE hub.runs SET counts = jsonb_set(counts, ARRAY[$2::text], to_jsonb(coalesce((counts->>$2)::int, 0) + $3::int)) WHERE id = $1",
        run, name, number)


async def consume(pool: asyncpg.Pool, broker: Any, run: str, kind: str, idle: float = 3.0) -> Counter:
    """Take what's in the topic. The offsets are committed after the database, so a crash means reading it again."""
    counts: Counter = Counter()
    await asyncio.to_thread(broker.ensure_topics)
    batch = await asyncio.to_thread(broker.take, kafka.TOPICS[kind], f"hub-{kind}", BATCH, idle)
    try:
        for message in batch.messages:
            try:
                record_id = uuid.UUID(json.loads(message.value)["record_id"])
            except (ValueError, KeyError, TypeError, AttributeError):
                logger.warning("A message without a record id at partition %s offset %s", message.partition, message.offset)
                continue
            async with pool.acquire() as connection, connection.transaction():
                changed = await connection.fetchval(
                    'UPDATE hub.records SET status = \'consumed\', run_id = $2, topic = $3, partition = $4, "offset" = $5, updated_at = now() '
                    "WHERE id = $1 AND kind = $6 AND status IN ('received', 'queued') RETURNING id",
                    record_id, run, kafka.TOPICS[kind], message.partition, message.offset, kind)
                if changed:
                    await event(connection, record_id, "consumed", "airflow")
                    await count(connection, run, "consumed")
                    counts["consumed"] += 1
        await asyncio.to_thread(batch.commit)
    finally:
        await asyncio.to_thread(batch.close)
    return counts


def check(kind: str, raw: str) -> Dict[str, Any]:
    """What validation makes of one record."""
    parsed, reasons = {"hl7": hl7.read_message, "eligibility": eligibility.read_row, "claim": x12.read_claim}[kind](raw)
    parsed, reasons = intake.clean_all(parsed), intake.clean_all(reasons[:50])
    key, summary = None, ""
    if kind == "hl7" and parsed:
        key, summary = parsed["control_id"], f"Lab results for {parsed['mrn']}, {len(parsed['results'])} results"
    elif kind == "eligibility" and parsed:
        key = f"{parsed['payer_id']}|{parsed['member_id']}|{parsed['coverage_start']}"
        summary = f"Coverage for {parsed['mrn'] or '(no MRN)'}, {parsed['payer_name'] or '(no payer)'}"
    elif kind == "claim" and parsed:
        key = f"{parsed['payer']['id']}|{parsed['claim_number']}"
        total = "" if parsed["total"] is None else f", {parsed['total']:.2f}"
        summary = f"Claim {parsed['claim_number'][:40] or '(no number)'}{total}"
    content = hashlib.sha256((raw if kind == "hl7" else json.dumps(parsed, sort_keys=True)).encode()).hexdigest()
    return {"parsed": parsed or None, "reasons": reasons, "summary": summary[:200],
            "record_key": None if reasons else key, "content_hash": None if reasons else content}


async def _waiting(pool: asyncpg.Pool, kind: str, status: str) -> List[asyncpg.Record]:
    return await pool.fetch("SELECT id, workspace FROM hub.records WHERE kind = $1 AND status = $2 ORDER BY received_at, line, id", kind, status)


async def validate(pool: asyncpg.Pool, run: str, kind: str) -> Counter:
    counts: Counter = Counter()
    for row in await _waiting(pool, kind, "consumed"):
        async with pool.acquire() as connection, connection.transaction():
            raw = await connection.fetchval("SELECT raw FROM hub.records WHERE id = $1 AND status = 'consumed' FOR UPDATE", row["id"])
            if raw is None:
                continue
            found = check(kind, raw)
            status = "rejected" if found["reasons"] else "valid"
            await connection.execute(
                "UPDATE hub.records SET status = $2, parsed = $3, reasons = $4, summary = $5, record_key = $6, content_hash = $7, "
                "rejected_by = $8, run_id = $9, updated_at = now() WHERE id = $1",
                row["id"], status, found["parsed"], found["reasons"], found["summary"], found["record_key"], found["content_hash"],
                "validate" if found["reasons"] else None, run)
            await event(connection, row["id"], status, "airflow", {"reasons": found["reasons"]} if found["reasons"] else None)
            await count(connection, run, status)
            counts[status] += 1
    return counts


async def map_records(pool: asyncpg.Pool, run: str, kind: str) -> Counter:
    counts: Counter = Counter()
    for row in await _waiting(pool, kind, "valid"):
        async with pool.acquire() as connection, connection.transaction():
            record = await connection.fetchrow(
                "SELECT parsed, record_key FROM hub.records WHERE id = $1 AND status = 'valid' FOR UPDATE", row["id"])
            if not record:
                continue
            parsed = record["parsed"]
            resources = (fhir.lab_resources(parsed) if kind == "hl7" else fhir.coverage_resources(parsed, record["record_key"])
                         if kind == "eligibility" else fhir.claim_resources(parsed, record["record_key"]))
            await connection.execute("UPDATE hub.records SET status = 'mapped', resources = $2, run_id = $3, updated_at = now() WHERE id = $1",
                                     row["id"], resources, run)
            await event(connection, row["id"], "mapped", "airflow")
            await count(connection, run, "mapped")
            counts["mapped"] += 1
    return counts


async def _resource(connection: asyncpg.Connection, workspace: str, resource_type: str, resource_id: str) -> Optional[dict]:
    return await connection.fetchval("SELECT resource FROM hub.fhir_resources WHERE workspace = $1 AND resource_type = $2 AND id = $3",
                                     workspace, resource_type, resource_id)


async def _against_lab_record(connection: asyncpg.Connection, record: asyncpg.Record) -> Optional[Dict[str, str]]:
    """The lab feed's rules that need what's stored already."""
    parsed, workspace = record["parsed"], record["workspace"]
    known = await _resource(connection, workspace, "Patient", parsed["mrn"])
    if known and parsed["birth_date"] and known.get("birthDate") not in (None, parsed["birth_date"]):
        return {"where": "PID-7", "text": f"Birth date does not match the record of patient {parsed['mrn']}"}
    other = await connection.fetchval(
        "SELECT EXISTS (SELECT 1 FROM hub.records WHERE workspace = $1 AND kind = 'hl7' AND status = 'loaded' "
        "AND parsed->>'order' = $2 AND parsed->>'mrn' <> $3)", workspace, parsed["order"], parsed["mrn"])
    if other:
        return {"where": "OBR-3", "text": f"Order {parsed['order'][:40]} belongs to a different patient"}
    for result, resource in zip(parsed["results"], record["resources"][1:]):
        current = await _resource(connection, workspace, "Observation", resource["id"])
        if current and not result["corrected"]:
            return {"where": f"OBX-{result['set_id']}",
                    "text": f"{result['loinc']} is already final for order {parsed['order'][:40]}; send status C to correct it"}
    return None


async def load_one(connection: asyncpg.Connection, record: asyncpg.Record) -> Dict[str, Any]:
    """Load one mapped record, in the caller's transaction. Gives its new status."""
    kind, workspace = record["kind"], record["workspace"]
    earlier = await connection.fetchrow(
        "SELECT id, content_hash FROM hub.records WHERE workspace = $1 AND kind = $2 AND record_key = $3 AND status = 'loaded' FOR UPDATE",
        workspace, kind, record["record_key"])
    refused = None
    if earlier and (kind == "hl7" or earlier["content_hash"] == record["content_hash"]):
        return {"status": "duplicate", "of": str(earlier["id"])}
    if kind == "hl7":
        refused = await _against_lab_record(connection, record)
    elif kind == "claim":
        number, frequency = record["parsed"]["claim_number"], record["parsed"]["frequency"]
        if earlier and frequency == "1":
            refused = {"where": "CLM05-3", "text": f"Claim {number} is already loaded; use 7 to replace it or 8 to void it"}
        elif not earlier and frequency != "1":
            refused = {"where": "CLM05-3", "text": f"There is no claim {number} from this payer to {'replace' if frequency == '7' else 'void'}"}
    if refused:
        return {"status": "rejected", "reasons": [refused]}

    if earlier:  # The newer one takes the key over
        await connection.execute("UPDATE hub.records SET record_key = NULL, replaced_by = $2, updated_at = now() WHERE id = $1",
                                 earlier["id"], record["id"])
    for resource in record["resources"]:
        if kind == "hl7" and resource["resourceType"] == "Patient" and await _resource(connection, workspace, "Patient", resource["id"]):
            continue
        await records.put(connection, workspace, resource, record["id"])
    return {"status": "loaded", **({"replaces": str(earlier["id"])} if earlier else {})}


async def load(pool: asyncpg.Pool, run: str, kind: str) -> Counter:
    counts: Counter = Counter()
    for row in await _waiting(pool, kind, "mapped"):
        async with pool.acquire() as connection, connection.transaction():
            await records.lock_workspace(connection, row["workspace"])
            record = await connection.fetchrow("SELECT * FROM hub.records WHERE id = $1 AND status = 'mapped' FOR UPDATE", row["id"])
            if not record:
                continue
            found = await load_one(connection, record)
            status = found.pop("status")
            reasons = found.get("reasons", [])
            await connection.execute(
                "UPDATE hub.records SET status = $2, reasons = $3, rejected_by = $4, run_id = $5, updated_at = now() WHERE id = $1",
                row["id"], status, reasons, "load" if status == "rejected" else None, run)
            await event(connection, row["id"], status, "airflow", found or None)
            await count(connection, run, status)
            counts[status] += 1
    return counts


async def run_step(
    pool: asyncpg.Pool, broker: Any, settings: Settings, step: str, run: str, kind: Optional[str] = None,
    dag: Optional[str] = None, failed: bool = False, idle: float = 3.0,
) -> Dict[str, int]:
    if step in ("consume", "validate", "map", "load") and not kind:
        raise ValueError(f"{step} needs --kind")
    async with pool.acquire() as connection:
        if step != "finish":
            await start_run(connection, run, dag or DAGS[kind], kind, step)
    if step == "consume":
        counts = await consume(pool, broker, run, kind, idle)
    elif step == "validate":
        counts = await validate(pool, run, kind)
    elif step == "map":
        counts = await map_records(pool, run, kind)
    elif step == "load":
        counts = await load(pool, run, kind)
        if not counts["loaded"]:  # A try before this one may have stored something and died: data_checks still has to hear of it
            counts["loaded"] = await pool.fetchval("SELECT count(*) FROM hub.records WHERE run_id = $1 AND status = 'loaded'", run)
        counts = +counts
    elif step == "quarantine":
        counts = await quarantine.quarantine(pool, run, settings.HUB_DBT_TARGET)
    else:
        await quarantine.after(pool, run, settings.HUB_DBT_TARGET)
        counts = Counter()
        await pool.execute("UPDATE hub.runs SET status = $2, step = 'finish', finished_at = coalesce(finished_at, now()) WHERE id = $1",
                           run, "failed" if failed else "success")
    return dict(counts)


def arguments(argv: Optional[List[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="python -m service_hub.steps", description="One step of the data hub's pipeline")
    parser.add_argument("step", choices=("consume", "validate", "map", "load", "quarantine", "finish"))
    parser.add_argument("--run", required=True, help="Airflow's run id with the DAG's name before it")
    parser.add_argument("--kind", choices=intake.KINDS)
    parser.add_argument("--dag", help="The DAG's name, if it isn't the usual one for the kind")
    parser.add_argument("--failed", action="store_true", help="With finish: the run failed")
    return parser.parse_args(argv)


async def main(argv: Optional[List[str]] = None, settings: Optional[Settings] = None, broker: Any = None) -> Dict[str, int]:
    chosen = arguments(argv)
    settings = settings or Settings()
    pool = await connect(settings.HUB_DATABASE_URL)
    try:
        return await run_step(pool, broker or kafka.Kafka(settings.HUB_KAFKA), settings, chosen.step, chosen.run, chosen.kind,
                              chosen.dag, chosen.failed)
    finally:
        await pool.close()


if __name__ == "__main__":
    handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(PrivateFormatter("%(asctime)s - %(name)s - %(levelname)s - %(message)s"))
    logging.basicConfig(level=logging.INFO, handlers=[handler])
    try:
        print(json.dumps(asyncio.run(main())))
    except SystemExit:
        raise
    except Exception as error:  # An error's own words may hold what a record says, so only its kind and place are logged
        logger.error("Step failed: %s\n%s", type(error).__name__, "".join(traceback.format_tb(error.__traceback__)))
        sys.exit(1)
