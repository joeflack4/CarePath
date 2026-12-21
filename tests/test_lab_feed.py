"""The lab feed: reading HL7, storing results, MLLP, and what's served in both deployment shapes."""
import asyncio
from datetime import datetime, timezone

import pytest

from features.lab_feed import ingest, mllp, routes, store
from features.lab_feed.hl7 import Hl7Error, Message, parse_time
from features.lab_feed.ingest import process_message
from features.lab_feed.store import feed_report, open_db, rows
from features.lab_feed.synthetic import PATIENTS, build_message

HEMOGLOBIN, LEUKOCYTES = "718-7", "6690-2"
OBSERVED = datetime(2024, 3, 5, 10, tzinfo=timezone.utc)


def message(control_id="C1", patient=PATIENTS[1], values=None, order="F1", **options):
    return build_message(patient, "CBC", control_id, order, OBSERVED, values or {HEMOGLOBIN: 9.8, LEUKOCYTES: 8.0}, **options)


@pytest.fixture
def db():
    connection = open_db()
    yield connection
    connection.close()


# Reading HL7

def test_fields_repeats_and_escapes():
    parsed = Message(message(patient=PATIENTS[4], values={LEUKOCYTES: "a|b\\c"}))
    assert parsed.first("MSH").field(10) == "C1"
    assert parsed.first("MSH").component(9, 2) == "R01"
    assert len(parsed.first("PID").repeats(3)) == 2
    assert parsed.first("PID").component(5) == "O'Neil"
    assert parsed.first("OBX").text(5) == "a|b\\c"
    assert parsed.unescape(r"A\T\B\S\C\R\D\E\\F\ \X41\\.br\x") == "A&B^C~D\\| A\nx"


def test_other_separators():
    parsed = Message("MSH*:;!%*LAB\nPID*1**12:x;34")
    assert parsed.first("PID").repeats(3) == ["12:x", "34"]
    assert parsed.unescape("!F!") == "*"


@pytest.mark.parametrize("text, expected", [
    ("20240305102030", "2024-03-05T10:20:30.000Z"),
    ("20240305102030.123-0500", "2024-03-05T15:20:30.000Z"),
    ("202403050030+0100", "2024-03-04T23:30:00.000Z"),
    ("2024", "2024-01-01T00:00:00.000Z"),
    ("20240230", None),
    ("soon", None),
])
def test_times(text, expected):
    time = parse_time(text)
    assert (time and store.iso(time)) == expected


@pytest.mark.parametrize("text", ["", "hello", "MSH|^", "MSH|^~|LAB|X"])
def test_not_hl7(text):
    with pytest.raises(Hl7Error):
        Message(text)


# Storing

def test_stores_results(db):
    ack = process_message(db, message())
    assert "\rMSA|AA|C1" in ack and "ACK^R01" in ack
    found = {row["loinc"]: row for row in rows(db, "SELECT * FROM results")}
    assert (found[HEMOGLOBIN]["value_num"], found[HEMOGLOBIN]["flag"]) == (9.8, "L")
    assert found[LEUKOCYTES]["flag"] == "N"


def test_a_repeated_message_is_accepted_but_stored_once(db):
    process_message(db, message())
    assert "MSA|AA|C1" in process_message(db, message())
    assert len(rows(db, "SELECT * FROM results")) == 2
    assert feed_report(db)["totals"] == {"received": 2, "processed": 1, "rejected": 0, "duplicate": 1}


def test_a_correction_replaces_the_result(db):
    process_message(db, message())
    assert "MSA|AA" in process_message(db, message("C2", values={HEMOGLOBIN: 12.0}, status="C"))
    [row] = rows(db, "SELECT * FROM results WHERE loinc = ?", HEMOGLOBIN)
    assert (row["value_num"], row["status"], row["version"], row["flag"]) == (12.0, "C", 2, "N")


def test_text_results(db):
    process_message(db, message(values={LEUKOCYTES: "Hemolyzed | recollect"}))
    assert rows(db, "SELECT value_num, value_text FROM results") == [
        {"value_num": None, "value_text": "Hemolyzed | recollect"}]


def drop(name):
    return lambda text: "\r".join(line for line in text.split("\r") if not line.startswith(name))


def change(old, new):
    return lambda text: text.replace(old, new)


@pytest.mark.parametrize("damage, code, reason", [
    (change("|9.8|", "|abc|"), "AE", "not numeric"),
    (change("|9.8|", "|nan|"), "AE", "not numeric"),
    (change("|8.0|", "|abc|"), "AE", "OBX-2"),  # The first result is good, but isn't kept
    (change(HEMOGLOBIN, "99999-9"), "AE", "unknown test code"),
    (change("^LN||9.8", "^L||9.8"), "AE", "coding system"),
    (change("|g/dL|", "|mg/dL|"), "AE", "unit"),
    (change("||||F|||", "||||P|||"), "AE", "result status"),
    (change("11.5-15.5|", "11.5-15.5|?"), "AE", "abnormal flag"),
    (change("|NM|", "|XX|"), "AE", "value type"),
    (change("|20240305100000", "|"), "AE", "observation time"),
    (drop("PID"), "AE", "PID segment"),
    (change("MRN1002^^^DEMO^MR~OLD1002^^^LEGACY^PI", ""), "AE", "PID-3"),
    (drop("OBR"), "AE", "OBR segment"),
    (change("F1^DEMOLAB", ""), "AE", "OBR-3"),
    (drop("OBX"), "AE", "No OBX"),
    (change("ORU^R01^ORU_R01", "ADT^A01"), "AR", "message type"),
    (change("|C1|", "||"), "AR", "control id"),
    (change("|2.5.1", "|3"), "AR", "version"),
    (lambda text: "not HL7", "AR", "MSH"),
])
def test_a_bad_message_only_adds_to_the_log(db, damage, code, reason):
    ack = process_message(db, damage(message()))
    assert f"\rMSA|{code}|" in ack and "\rERR|" in ack
    for table in ("patients", "orders", "results"):
        assert rows(db, f"SELECT * FROM {table}") == []
    [logged] = rows(db, "SELECT * FROM messages")
    assert (logged["status"], logged["ack_code"]) == ("rejected", code)
    assert reason in logged["error"]


@pytest.mark.parametrize("second, reason", [
    ({"values": {HEMOGLOBIN: 12.0}}, "already final"),
    ({"patient": PATIENTS[2], "status": "C"}, "different patient"),
])
def test_conflicts_with_a_stored_order_change_nothing(db, second, reason):
    def stored():
        return [rows(db, f"SELECT * FROM {table}") for table in ("patients", "orders", "results")]

    process_message(db, message())
    before = stored()
    assert reason in process_message(db, message("C2", **second))
    assert stored() == before


def test_old_messages_and_their_results_are_dropped(db, monkeypatch):
    monkeypatch.setattr(ingest, "MAX_MESSAGES", 3)
    for number in range(5):
        process_message(db, message(f"C{number}", order=f"F{number}"))
    assert [row["control_id"] for row in rows(db, "SELECT * FROM messages")] == ["C2", "C3", "C4"]
    assert len(rows(db, "SELECT * FROM orders")) == 3
    assert len(rows(db, "SELECT * FROM results")) == 6


# MLLP

def over_mllp(db, talk):
    """Run talk(reader, writer, port) against a listener."""

    async def run():
        server = await mllp.listen(db, 0)
        host, port = server.sockets[0].getsockname()
        assert host == "127.0.0.1"
        reader, writer = await asyncio.open_connection(host, port)
        try:
            return await asyncio.wait_for(talk(reader, writer, port), timeout=5)
        finally:
            writer.close()
            server.close()

    return asyncio.run(run())


def test_split_and_shared_packets(db):
    async def talk(reader, writer, port):
        data = b"noise" + mllp.frame(message("A", order="A")) + mllp.frame(message("B", order="B"))
        for part in (data[:3], data[3:100], data[100:-1], data[-1:]):  # The second message shares a packet, then is split
            writer.write(part)
            await writer.drain()
            await asyncio.sleep(0.02)
        return [await reader.readuntil(mllp.END) for _ in range(2)]

    first, second = over_mllp(db, talk)
    assert b"MSA|AA|A" in first and b"MSA|AA|B" in second


def test_a_message_that_is_too_long_ends_the_connection(db):
    async def talk(reader, writer, port):
        writer.write(mllp.START + b"x" * (mllp.MAX_MESSAGE_BYTES * 3))
        try:
            assert await reader.read() == b""
        except ConnectionError:
            pass
        return await mllp.send(port, [message()])  # Others can still connect

    [ack] = over_mllp(db, talk)
    assert "MSA|AA|C1" in ack
    assert feed_report(db)["totals"]["received"] == 1


def test_an_unexpected_error_is_answered(db, monkeypatch):
    def fail(*_):
        raise RuntimeError("secret detail")

    monkeypatch.setattr(mllp, "process_message", fail)
    [ack] = over_mllp(db, lambda reader, writer, port: mllp.send(port, [message()]))
    assert "MSA|AE" in ack and "secret" not in ack


# What's served

def test_startup_feed(target):
    report = target.db("/lab-feed/report").json()
    assert report["totals"] == {"received": 57, "processed": 51, "rejected": 5, "duplicate": 1}
    assert len(report["rejections"]) == 5
    assert report["timing"]["average_delay_s"] > 0
    assert sum(hour["received"] for hour in report["hourly"]) == 57
    assert "raw" not in report["recent"][0]


def test_fhir(target):
    [patient] = [p for p in target.db("/lab-feed/patients").json() if p["mrn"] == "MRN1001"]
    response = target.db(f"/lab-feed/fhir/Patient/{patient['id']}")
    assert response.headers["content-type"] == "application/fhir+json"
    assert response.json()["name"] == [{"family": "Rivera", "given": ["Mateo"]}]
    assert (response.json()["gender"], response.json()["birthDate"]) == ("male", "2019-03-14")

    bundle = target.db(f"/lab-feed/fhir/Observation?patient={patient['id']}&code=http://loinc.org|2823-3&_count=1").json()
    assert bundle["total"] > 1
    [entry] = bundle["entry"]
    corrected = entry["resource"]
    quantity = {"unit": "mmol/L", "system": "http://unitsofmeasure.org", "code": "mmol/L"}
    assert corrected["status"] == "corrected"
    assert corrected["meta"]["versionId"] == "2"
    assert corrected["code"]["coding"][0]["code"] == "2823-3"
    assert corrected["valueQuantity"] == {"value": 4.1, **quantity}
    assert corrected["interpretation"][0]["coding"][0]["code"] == "N"
    assert corrected["referenceRange"] == [{"low": {"value": 3.5, **quantity}, "high": {"value": 5.0, **quantity}}]

    for path, status in (("Patient/99", 404), ("Patient/x", 404), ("Observation", 400)):
        response = target.db(f"/lab-feed/fhir/{path}")
        assert (response.status_code, response.json()["resourceType"]) == (status, "OperationOutcome")


def test_samples_go_through_the_feed_and_are_limited(target):
    def send():
        return target.db_client.post(f"{target.prefix}/lab-feed/samples", content="MSH|visitor text")

    codes = [item["ack_code"] for item in send().json()]
    assert codes[:4] == ["AA"] * 4 and codes[4] in ("AE", "AR")
    report = target.db("/lab-feed/report").json()
    assert report["totals"] == {"received": 62, "processed": 54, "rejected": 6, "duplicate": 2}
    assert "visitor" not in str(report)
    for _ in range(routes.BATCHES_PER_MINUTE - 1):
        assert send().status_code == 200
    assert send().status_code == 429
