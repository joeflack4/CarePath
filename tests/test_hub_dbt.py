"""
The data hub's dbt project (service_hub/dbt), on a database of its own with rows written by hand.

It needs TEST_POSTGRES_URL and dbt, which isn't one of this environment's packages: install service_hub/dbt/requirements.txt
somewhere and point HUB_DBT_EXECUTABLE at its `dbt`. Without both, the tests are skipped.
"""
import asyncio
import json
import os
import shutil
import subprocess
import sys
import uuid
from datetime import date, timedelta
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

import pytest

ROOT = Path(__file__).resolve().parent.parent
RUN = ROOT / "service_hub" / "dbt" / "run.py"
DBT = os.environ.get("HUB_DBT_EXECUTABLE") or shutil.which("dbt")
ONE, TWO = "a" * 32, "b" * 32  # Two workspaces

sys.path.insert(0, str(RUN.parent))
from run import connection, only_findings  # noqa: E402

needs_dbt = pytest.mark.skipif("TEST_POSTGRES_URL" not in os.environ or not DBT, reason="TEST_POSTGRES_URL or dbt is missing")


def test_the_connection_comes_from_the_hubs_address():
    local = connection("postgresql://hub:p%40ss@localhost:55433/hub")
    assert local["HUB_DBT_PASSWORD"] == "p@ss" and local["HUB_DBT_PORT"] == "55433" and local["HUB_DBT_SSLMODE"] == "disable"
    assert connection("postgresql://u:p@db.example.com/hub?sslmode=verify-full")["HUB_DBT_SSLMODE"] == "verify-full"
    assert connection("postgresql://u:p@db.example.com/hub?channel_binding=require")["HUB_DBT_SSLMODE"] == "require"
    with_authority = connection("postgresql://u:p@db.example.com/hub?sslmode=verify-full&sslrootcert=/etc/ca.pem")
    assert with_authority["HUB_DBT_SSLROOTCERT"] == "/etc/ca.pem"


@pytest.mark.parametrize("statuses, findings", [
    (["success", "fail", "skipped"], True), (["fail", "warn", "pass"], True), (["fail", "error"], False), (["success"], False),
])
def test_failed_tests_are_findings_and_errors_are_not(tmp_path, statuses, findings):
    path = tmp_path / "run_results.json"
    path.write_text(json.dumps({"results": [{"status": status} for status in statuses]}))
    assert only_findings(path) is findings
    assert not only_findings(tmp_path / "none.json")  # dbt didn't get as far as running


def patient(mrn):
    return "Patient", mrn, mrn, {"birthDate": "2019-03-14", "gender": "male", "name": [{"family": "Rivera", "given": ["Mateo"]}]}


def coverage(key, mrn, payer="PAYER1", start="2020-01-01"):
    return "Coverage", key, mrn, {
        "status": "active", "subscriberId": "M1", "beneficiary": {"reference": f"Patient/{mrn}"},
        "payor": [{"identifier": {"value": payer}, "display": "A payer"}], "period": {"start": start},
    }


def claim(key, mrn, lines=(100, 80), total=None, day="2026-03-01", payer="PAYER1", status="active"):
    return "Claim", key, mrn, {
        "status": status, "identifier": [{"value": key.upper()}], "patient": {"reference": f"Patient/{mrn}"},
        "insurer": {"identifier": {"value": payer}}, "provider": {"identifier": {"value": "1234567893"}},
        "billablePeriod": {"start": day, "end": day},
        "diagnosis": [{"diagnosisCodeableConcept": {"coding": [{"code": "J06.9"}]}}],
        "item": [{"sequence": number, "productOrService": {"coding": [{"code": "99213"}]}, "servicedDate": day,
                  "quantity": {"value": 1}, "net": {"value": amount}} for number, amount in enumerate(lines, 1)],
        "total": {"value": sum(lines) if total is None else total},
    }


def result(key, mrn, day="2026-03-01"):
    return "Observation", key, mrn, {
        "code": {"coding": [{"code": "718-7"}]}, "valueQuantity": {"value": 12.1, "unit": "g/dL"}, "status": "final",
        "effectiveDateTime": f"{day}T10:00:00Z", "subject": {"reference": f"Patient/{mrn}"},
    }


LATER = (date.today() + timedelta(days=30)).isoformat()
# What's wrong with each, by the name of the test that should find it
BAD = {
    "claim_has_a_known_patient": (ONE, claim("unknown", "NOBODY")),
    "claim_total_is_sum_of_lines": (ONE, claim("wrong-total", "MRN1", total=999)),
    "claim_not_in_future": (ONE, claim("later", "MRN1", day=LATER)),
    "result_not_in_future": (ONE, result("lab-later", "MRN1", day=LATER)),
    "coverage_not_in_future": (ONE, coverage("cov-later", "MRN1", payer="PAYER2", start=LATER)),
    "coverage_has_a_known_patient": (ONE, coverage("cov-nobody", "NOBODY")),
    "claim_has_active_coverage": (ONE, claim("uncovered", "MRN1", payer="PAYER3")),
}
GOOD = [(ONE, claim("good", "MRN1")), (ONE, coverage("cov-good", "MRN1")), (ONE, result("lab-good", "MRN1")),
        (TWO, claim("other", "MRN1"))]  # MRN1 is known in the first workspace only


async def sql(url, *statements, fetch=None):
    import asyncpg

    connected = await asyncpg.connect(url)
    try:
        for statement, *values in statements:
            await connected.execute(statement, *values)
        return await connected.fetch(fetch) if fetch else None
    finally:
        await connected.close()


def dbt_build(url, folder):
    """One `dbt build`: its results, the manifest, and how it ended."""
    environment = {**os.environ, "HUB_DATABASE_URL": url, "HUB_DBT_EXECUTABLE": DBT,
                   "DBT_TARGET_PATH": str(folder / "target"), "DBT_LOG_PATH": str(folder / "logs")}
    outcome = subprocess.run([sys.executable, str(RUN), "build"], env=environment, capture_output=True, text=True, timeout=300)
    results = json.loads((folder / "target" / "run_results.json").read_text())["results"]
    return results, json.loads((folder / "target" / "manifest.json").read_text()), outcome


def failed_records(url, results, manifest):
    """By the name of each test that found rows: the records of those rows."""
    found = {}
    for one in results:
        node = manifest["nodes"].get(one["unique_id"])
        if node and node["resource_type"] == "test" and one["failures"]:
            assert node["schema"] == "hub_dbt_failures"
            rows_found = asyncio.run(sql(url, fetch=f'SELECT record_id FROM hub_dbt_failures."{node["alias"]}"'))
            found[node["name"]] = {row["record_id"] for row in rows_found}
    return found


def rows(workspace, resource, record):
    kind = {"Claim": "claim", "Coverage": "eligibility"}.get(resource[0], "hl7")
    resource_type, key, mrn, body = resource
    if record:
        yield ("INSERT INTO hub.records (id, workspace, kind, raw, status) VALUES ($1, $2, $3, 'x', 'loaded')", record, workspace, kind)
    yield ("INSERT INTO hub.fhir_resources (workspace, resource_type, id, patient_mrn, resource, record_id) "
           "VALUES ($1, $2, $3, $4, $5::jsonb, $6)", workspace, resource_type, key, mrn, json.dumps(body), record)


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    """A database with good and bad rows, after `dbt build`. Gives its address and the record of each bad row."""
    pytest.importorskip("asyncpg")
    base, name = urlsplit(os.environ["TEST_POSTGRES_URL"]), f"hub_dbt_test_{uuid.uuid4().hex[:8]}"
    url = urlunsplit(base._replace(path=f"/{name}"))
    asyncio.run(sql(os.environ["TEST_POSTGRES_URL"], (f"CREATE DATABASE {name}",)))
    try:
        records = {test: uuid.uuid4() for test in BAD}
        statements = [((ROOT / "service_hub" / "schema.sql").read_text(),)]
        statements += rows(ONE, patient("MRN1"), None)
        for test, (workspace, resource) in BAD.items():
            statements += rows(workspace, resource, records[test])
        for workspace, resource in GOOD:
            record = uuid.uuid4()
            if workspace == TWO:
                records["other_workspace"] = record
            statements += rows(workspace, resource, record)
        asyncio.run(sql(url, *statements))
        folder = tmp_path_factory.mktemp("dbt")
        yield url, records, folder, dbt_build(url, folder)
    finally:
        asyncio.run(sql(os.environ["TEST_POSTGRES_URL"], (f"DROP DATABASE IF EXISTS {name} WITH (FORCE)",)))


def data_tests(manifest):
    return {key: node for key, node in manifest["nodes"].items() if node["resource_type"] == "test"}


@needs_dbt
def test_every_rejecting_test_finds_its_bad_row_and_nothing_else(built):
    url, records, _, (results, manifest, outcome) = built
    assert outcome.returncode == 1, outcome.stdout  # Tests failed: findings, not an error of dbt's
    assert not [r for r in results if r["status"] == "error"], outcome.stdout
    expected = {test: {records[test]} for test in BAD if test != "claim_has_active_coverage"}
    expected["claim_has_a_known_patient"].add(records["other_workspace"])
    assert failed_records(url, results, manifest) == expected


@needs_dbt
def test_every_test_says_what_it_checks_and_only_coverage_warns(built):
    manifest = built[3][1]
    for node in data_tests(manifest).values():
        assert node["description"] and "\n" not in node["description"], node["name"]
    warns = {node["name"] for node in data_tests(manifest).values() if node["config"]["severity"].lower() == "warn"}
    assert warns == {"claim_has_active_coverage"}


@needs_dbt
def test_without_the_rejected_records_it_passes_and_the_tables_are_built(built):
    """What the quarantine does, and the second round."""
    url, records, folder, _ = built
    rejected = [record for test, record in records.items() if test != "claim_has_active_coverage"]
    asyncio.run(sql(url, ("DELETE FROM hub.fhir_resources WHERE record_id = ANY($1::uuid[])", rejected)))
    results, manifest, outcome = dbt_build(url, folder)
    assert outcome.returncode == 0, outcome.stdout
    assert failed_records(url, results, manifest) == {"claim_has_active_coverage": {records["claim_has_active_coverage"]}}
    claims = asyncio.run(sql(url, fetch="SELECT claim_number, coverage_status FROM hub_dbt.fct_claims"))
    assert {row["claim_number"]: row["coverage_status"] for row in claims} == {"GOOD": "active", "UNCOVERED": "none"}
    found = asyncio.run(sql(url, fetch="SELECT table_schema, table_name FROM information_schema.tables "
                                       "WHERE table_schema LIKE 'hub!_%' ESCAPE '!'"))
    assert {row["table_schema"] for row in found} == {"hub_dbt", "hub_dbt_failures"}
    assert {"fct_claims", "fct_claim_lines", "dim_patients", "patient_summary"} <= {row["table_name"] for row in found}
