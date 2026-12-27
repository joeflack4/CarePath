"""
The data hub with a database and a Kafka in memory: from a file to loaded resources, and back out again.

Runs only when TEST_POSTGRES_URL is set. It empties the hub's schema of that database before each test.
"""
import asyncio
import json
import os
import uuid

import asyncpg
import pytest

from service_hub import intake, kafka, records, samples, steps
from service_hub.db import connect
from service_hub.settings import Settings

pytestmark = pytest.mark.skipif("TEST_POSTGRES_URL" not in os.environ, reason="TEST_POSTGRES_URL is not set")
WORKSPACE, OTHER = "a" * 32, "b" * 32
KEY = "test-only-hub-key-0123456789-abcdef"


class Hub:
    def __init__(self, tmp_path):
        self.url = os.environ["TEST_POSTGRES_URL"]
        self.broker = kafka.MemoryKafka()
        self.target = tmp_path / "target"
        self.target.mkdir()
        self.settings = Settings(HUB_DATABASE_URL=self.url, HUB_APP_KEY=KEY, HUB_DBT_TARGET=str(self.target))
        self.runs = 0

    def run(self, action):
        """Await action(pool)."""
        async def go():
            pool = await connect(self.url, apply_schema=False)
            try:
                return await action(pool)
            finally:
                await pool.close()

        return asyncio.run(go())

    def query(self, sql, *values):
        return self.run(lambda pool: pool.fetch(sql, *values))

    def step(self, name, kind=None, run=None):
        self.runs += 0 if run else 1
        args = [name, "--run", run or f"run-{self.runs}", *(["--kind", kind] if kind else [])]
        return asyncio.run(steps.main(args, self.settings, self.broker))

    def send(self, kind, *raws, workspace=WORKSPACE, most=1000):
        """What the API does with a file whose records these are."""
        async def add(pool):
            async with pool.acquire() as connection, connection.transaction():
                stored = await records.add_file(connection, workspace, kind, "test", "upload", "".join(raws), list(raws), "hub", most)
            await records.publish(pool, self.broker, stored["records"])
            return [uuid.UUID(i) for i in stored["records"]]

        return self.run(add)

    def process(self, kind):
        return [self.step(name, kind) for name in ("consume", "validate", "map", "load")]

    def load(self, kind, *raws, **options):
        ids = self.send(kind, *raws, **options)
        self.process(kind)
        return ids

    def record(self, record_id):
        return self.query("SELECT * FROM hub.records WHERE id = $1", record_id)[0]

    def statuses(self, ids):
        return [self.record(i)["status"] for i in ids]

    def resources(self, resource_type, workspace=WORKSPACE):
        rows = self.query("SELECT * FROM hub.fhir_resources WHERE workspace = $1 AND resource_type = $2 ORDER BY id", workspace, resource_type)
        return {row["id"]: row for row in rows}

    def dbt(self, *tests, command="build"):
        """Leave what dbt would: (name, severity, record ids that fail)."""
        nodes, results = {}, []

        async def tables(pool):
            await pool.execute("DROP SCHEMA IF EXISTS hub_dbt_failures CASCADE; CREATE SCHEMA hub_dbt_failures")
            for name, severity, failing in tests:
                await pool.execute(f"CREATE TABLE hub_dbt_failures.{name} (record_id text)")
                await pool.executemany(f"INSERT INTO hub_dbt_failures.{name} VALUES ($1)", [(str(i) if i else None,) for i in failing])

        self.run(tables)
        for name, severity, failing in tests:
            nodes[f"test.hub.{name}"] = {"resource_type": "test", "name": name, "alias": name, "description": f"About {name}",
                                         "config": {"severity": severity}}
            status = "pass" if not failing else "warn" if severity == "warn" else "fail"
            results.append({"unique_id": f"test.hub.{name}", "status": status, "failures": len(failing)})
        (self.target / "manifest.json").write_text(json.dumps({"nodes": nodes}))
        (self.target / "run_results.json").write_text(json.dumps({"args": {"which": command}, "results": results}))


@pytest.fixture
def hub(tmp_path):
    async def empty():
        connection = await asyncpg.connect(os.environ["TEST_POSTGRES_URL"])
        await connection.execute("DROP SCHEMA IF EXISTS hub CASCADE; DROP SCHEMA IF EXISTS hub_dbt_failures CASCADE")
        await connection.close()
        await (await connect(os.environ["TEST_POSTGRES_URL"])).close()

    asyncio.run(empty())
    return Hub(tmp_path)


def good(kind):
    return intake.split(kind, samples.sample(kind, "good")[1], 100)


def eligibility_row(member="M1", mrn="MRN5000", first="Ada", born="1990-02-02", start="2024-01-01", plan="Plan A"):
    header = "member_id,mrn,first_name,last_name,birth_date,sex,payer_id,payer_name,plan_name,group_number,coverage_start,coverage_end,status"
    return f"{header}\n{member},{mrn},{first},Byron,{born},F,PAYER-DEMO-01,Demo Health Plan,{plan},,{start},,active"


def claim(frequency="1", charge=None, mrn=None, number=None, base=None):
    raw = base or good("claim")[0]
    raw = raw.replace("*11:B:1*", f"*11:B:{frequency}*")
    if charge:
        raw = raw.replace("*147.50*", f"*{charge}*").replace("*125.00*", f"*{float(charge) - 22.5:.2f}*")
    if mrn:
        raw = raw.replace("REF*EA*MRN1001", f"REF*EA*{mrn}")
    return raw


def total(hub):
    return [row["resource"]["total"]["value"] for row in hub.resources("Claim").values()]


def test_from_a_file_to_resources_and_the_runs_counts(hub):
    sent = {kind: hub.send(kind, *good(kind)) for kind in intake.KINDS}
    assert {r["status"] for r in hub.query("SELECT status FROM hub.records")} == {"queued"}
    for kind, ids in sent.items():
        for name in ("consume", "validate", "map", "load"):
            counts = hub.step(name, kind, run=f"r-{kind}")
        hub.step("finish", kind, run=f"r-{kind}")
        assert counts == {"loaded": len(ids)} and hub.statuses(ids) == ["loaded"] * len(ids)
    run = hub.query("SELECT * FROM hub.runs WHERE id = 'r-claim'")[0]
    assert (run["dag"], run["status"], run["step"]) == ("claims", "success", "finish")
    assert run["counts"] == {"consumed": 3, "valid": 3, "mapped": 3, "loaded": 3} and run["finished_at"]
    assert len(hub.resources("Patient")) == 7  # The five children, and the two adults of the samples
    assert len(hub.resources("Claim")) == 3 and len(hub.resources("Coverage")) == 7 and hub.resources("Observation")
    assert hub.resources("Patient")["MRN1003"]["record_id"] is not None
    history = [r["what"] for r in hub.query("SELECT what FROM hub.events WHERE record_id = $1 ORDER BY id", sent["claim"][0])]
    assert history == ["received", "queued", "consumed", "valid", "mapped", "loaded"]
    assert hub.broker.size("intake.claims", "hub-claim") == (3, 0)


def test_a_step_twice_and_a_message_twice_change_nothing(hub):
    ids = hub.load("claim", *good("claim"))
    before = hub.query("SELECT count(*) FROM hub.events")[0][0]
    hub.broker.committed.clear()  # As if the offsets were never committed
    assert hub.process("claim") == [{}, {}, {}, {}]
    assert hub.query("SELECT count(*) FROM hub.events")[0][0] == before and hub.statuses(ids) == ["loaded"] * 3


def test_a_record_read_before_it_was_marked_queued(hub):
    async def add(pool):
        async with pool.acquire() as connection, connection.transaction():
            stored = await records.add_file(connection, WORKSPACE, "claim", "test", "upload", "x", good("claim")[:1], "hub", 100)
        return uuid.UUID(stored["records"][0])

    record_id = hub.run(add)
    hub.broker.publish("intake.claims", [("k", json.dumps({"record_id": str(record_id)}).encode()), ("k", b"rubbish")])
    assert hub.step("consume", "claim") == {"consumed": 1}


def test_the_same_file_again_is_duplicates(hub):
    for kind in intake.KINDS:
        raws = good(kind)
        hub.load(kind, *raws)
        before = hub.query("SELECT resource FROM hub.fhir_resources ORDER BY id, resource_type")
        again = hub.load(kind, *raws)
        assert hub.statuses(again) == ["duplicate"] * len(raws)
        assert hub.query("SELECT resource FROM hub.fhir_resources ORDER BY id, resource_type") == before


def test_claim_replacement_and_void(hub):
    first = claim()
    one = hub.load("claim", first)[0]
    changed = hub.load("claim", claim(base=first, charge="200.00"))[0]
    assert hub.record(changed)["status"] == "rejected" and hub.record(changed)["rejected_by"] == "load" and total(hub) == [147.5]
    seven = hub.load("claim", claim("7", "200.00", base=first))[0]
    assert hub.record(seven)["status"] == "loaded" and total(hub) == [200.0]
    assert (hub.record(one)["replaced_by"], hub.record(one)["record_key"], hub.record(one)["status"]) == (seven, None, "loaded")
    eight = hub.load("claim", claim("8", "200.00", base=first))[0]
    assert hub.record(eight)["status"] == "loaded"
    assert [r["resource"]["status"] for r in hub.resources("Claim").values()] == ["cancelled"]
    assert hub.statuses(hub.load("claim", claim("8", "200.00", base=first))) == ["duplicate"]
    unknown = hub.load("claim", claim("7"))[0]
    assert "no claim" in hub.record(unknown)["reasons"][0]["text"]


def test_an_eligibility_row_with_the_same_key_updates(hub):
    one = hub.load("eligibility", eligibility_row())[0]
    two = hub.load("eligibility", eligibility_row(plan="Plan B", first="Augusta"))[0]
    assert hub.statuses([one, two]) == ["loaded", "loaded"] and hub.record(one)["replaced_by"] == two
    [coverage] = hub.resources("Coverage").values()
    assert coverage["record_id"] == two and coverage["version"] == 2 and coverage["resource"]["class"][0]["value"] == "Plan B"
    assert hub.resources("Patient")["MRN5000"]["resource"]["name"][0]["given"] == ["Augusta"]


def test_a_lab_result_changes_only_by_a_correction(hub):
    first = good("hl7")[0]
    one = hub.load("hl7", first)[0]
    resent = first.replace("|P|2.5.1", "x|P|2.5.1", 0).replace("HUB", "NEW")  # Another control id, the same order
    again = hub.load("hl7", resent)[0]
    assert hub.record(again)["rejected_by"] == "load" and "already final" in hub.record(again)["reasons"][0]["text"]
    value = hub.record(one)["parsed"]["results"][0]["value"]
    corrected = resent.replace("NEW", "FIX").replace("||||F|||", "||||C|||").replace(f"|{value:g}|", f"|{value + 1:g}|", 1)
    two = hub.load("hl7", corrected)[0]
    assert hub.record(two)["status"] == "loaded"
    changed = [r for r in hub.resources("Observation").values() if r["resource"]["valueQuantity"]["value"] == value + 1]
    assert changed[0]["resource"]["status"] == "corrected" and changed[0]["resource"]["meta"]["versionId"] == "2"
    mrn = hub.record(one)["parsed"]["mrn"]
    elsewhere = first.replace(mrn, "MRN1005" if mrn != "MRN1005" else "MRN1004").replace("HUB", "OTH").replace("|2019", "|1900")
    other = hub.load("hl7", elsewhere)[0]
    assert hub.record(other)["status"] == "rejected"

    hub.dbt(("result_dates", "error", [two]))  # Taking the correction out again brings the first value back
    assert hub.step("quarantine") == {"rejected": 1}
    assert all(r["resource"]["status"] == "final" and r["record_id"] == one for r in hub.resources("Observation").values())


def test_quarantine_brings_back_what_an_update_replaced(hub):
    first = claim()
    one = hub.load("claim", first)[0]
    two = hub.load("claim", claim("7", "200.00", base=first))[0]
    hub.dbt(("claim_totals", "error", [two, None]))
    assert hub.step("quarantine", run="checks") == {"rejected": 1}
    assert hub.statuses([one, two]) == ["loaded", "rejected"] and total(hub) == [147.5]
    record = hub.record(two)
    assert record["rejected_by"] == "dbt" and record["reasons"] == [{"where": "claim_totals", "text": "About claim_totals"}]
    assert hub.record(one)["replaced_by"] is None and hub.record(one)["record_key"] == record["record_key"]
    assert hub.statuses(hub.load("claim", claim("7", "300.00", base=first))) == ["loaded"] and total(hub) == [300.0]
    assert hub.step("quarantine", run="checks") == {}  # Twice changes nothing
    assert hub.query("SELECT status, failures FROM hub.checks WHERE run_id = 'checks' AND round = 1")[0]["status"] == "fail"


def test_quarantine_of_a_replaced_record_leaves_the_newer_one(hub):
    first = claim()
    one = hub.load("claim", first)[0]
    two = hub.load("claim", claim("7", "200.00", base=first))[0]
    three = hub.load("claim", claim("7", "300.00", base=first))[0]
    hub.dbt(("claim_totals", "error", [two]))
    hub.step("quarantine")
    assert total(hub) == [300.0] and hub.record(one)["replaced_by"] == three


def test_quarantine_keeps_patients_that_others_gave(hub):
    one = hub.load("eligibility", eligibility_row())[0]
    two = hub.load("eligibility", eligibility_row(member="M2", first="Augusta"))[0]
    child = hub.load("eligibility", eligibility_row(member="M3", mrn="MRN1001", first="Changed", born="2019-03-14"))[0]
    assert hub.resources("Patient")["MRN1001"]["resource"]["name"][0]["given"] == ["Changed"]

    hub.dbt(("starts", "error", [two, child]))
    assert hub.step("quarantine") == {"rejected": 2}
    patients = hub.resources("Patient")
    assert patients["MRN5000"]["record_id"] == one and patients["MRN5000"]["resource"]["name"][0]["given"] == ["Ada"]
    assert patients["MRN1001"]["record_id"] is None and patients["MRN1001"]["resource"]["name"][0]["given"] == ["Mateo"]
    hub.dbt(("starts", "error", [one]))
    hub.step("quarantine")
    assert "MRN5000" not in hub.resources("Patient") and not hub.resources("Coverage")


def test_warnings_come_and_go_and_the_second_round_is_kept(hub):
    ids = hub.load("claim", *good("claim"))
    hub.dbt(("active_coverage", "warn", ids[:2]), ("known_patient", "error", []))
    assert hub.step("quarantine", run="checks") == {"warned": 2}
    assert hub.statuses(ids) == ["loaded"] * 3
    assert hub.record(ids[0])["warnings"] == [{"where": "active_coverage", "text": "About active_coverage"}]
    hub.dbt(("active_coverage", "warn", ids[:1]), ("known_patient", "error", []), command="test")
    assert hub.step("quarantine", run="checks") == {}
    assert hub.record(ids[1])["warnings"] == []
    hub.step("finish", run="checks")
    rows = hub.query("SELECT round, name, status FROM hub.checks WHERE run_id = 'checks' AND round = 2 ORDER BY name")
    assert [(r["name"], r["status"]) for r in rows] == [("active_coverage", "warn"), ("known_patient", "pass")]
    assert hub.query("SELECT status, dag FROM hub.runs WHERE id = 'checks'")[0]["dag"] == "data_checks"


def test_workspaces_are_apart(hub):
    raws = good("claim")
    hub.load("claim", *raws)
    other = hub.load("claim", *raws, workspace=OTHER)
    assert hub.statuses(other) == ["loaded"] * 3
    assert len(hub.resources("Claim", OTHER)) == len(hub.resources("Claim")) == 3 and len(hub.resources("Patient", OTHER)) == 5


def test_a_workspace_keeps_only_so_many_records(hub):
    first = hub.load("eligibility", eligibility_row())[0]
    hub.load("claim", claim(mrn="MRN5000"))
    later = hub.load("claim", claim(), most=2)
    assert not hub.query("SELECT 1 FROM hub.records WHERE id = $1", first) and hub.statuses(later) == ["loaded"]
    assert not hub.resources("Coverage") and "MRN5000" in hub.resources("Patient")  # A claim that stays is about them
    with pytest.raises(intake.IntakeError) as full:
        hub.send("claim", claim(), claim(), most=2), hub.send("claim", claim(), most=2)
    assert full.value.status == 429


def test_unused_workspaces_are_deleted(hub):
    hub.load("claim", claim())
    hub.load("claim", claim(), workspace=OTHER)
    for table, column in (("files", "received_at"), ("records", "updated_at"), ("fhir_resources", "updated_at")):
        hub.query(f"UPDATE hub.{table} SET {column} = now() - interval '8 days' WHERE workspace = $1", WORKSPACE)
    hub.run(lambda pool: records.delete_unused(pool, 7))
    assert {r["workspace"] for r in hub.query("SELECT workspace FROM hub.fhir_resources")} == {OTHER}
    assert {r["workspace"] for r in hub.query("SELECT workspace FROM hub.records")} == {OTHER}


def test_what_kafka_did_not_take_is_published_later_and_again_after_a_restart(hub):
    hub.broker.up = False
    ids = hub.send("claim", claim())
    assert hub.statuses(ids) == ["received"]
    hub.broker.up = True
    assert hub.run(lambda pool: records.publish_waiting(pool, hub.broker, older_than=0)) == 1
    hub.step("consume", "claim")
    hub.broker = kafka.MemoryKafka()  # Kafka started again, empty
    hub.run(records.requeue)
    assert hub.statuses(ids) == ["received"]
    hub.run(lambda pool: records.publish_waiting(pool, hub.broker))
    hub.process("claim")
    assert hub.statuses(ids) == ["loaded"]


def test_making_room_undoes_many_records_at_once(hub):
    """The oldest go: what a newer record also gave stays, a patient whose data stays is kept, and the rest is deleted."""
    first = hub.load("eligibility", eligibility_row(), eligibility_row(member="M9", mrn="MRN5001"))
    two = hub.load("eligibility", eligibility_row(plan="Plan B"))[0]
    hub.load("eligibility", eligibility_row(member="M3", mrn="MRN1001", first="Changed", born="2019-03-14"))
    hub.load("claim", claim(mrn="MRN5001"))
    hub.load("claim", claim(), most=2)  # Only the claim before it and this one stay
    assert not hub.query("SELECT 1 FROM hub.records WHERE id = ANY($1::uuid[])", [*first, two])
    patients = hub.resources("Patient")
    assert not hub.resources("Coverage") and "MRN5000" not in patients and patients["MRN5001"]["record_id"] is None
    assert patients["MRN1001"]["record_id"] is None and patients["MRN1001"]["resource"]["name"][0]["given"] == ["Mateo"]
    assert len(hub.resources("Claim")) == 2
