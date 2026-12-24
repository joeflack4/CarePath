"""The lab feed: HL7 reading, ingest into the shared record, MLLP and the feed report."""
import asyncio
from datetime import datetime, timezone

import pytest

from features.lab_feed import mllp
from features.lab_feed.hl7 import Hl7Error, Message, parse_time
from features.lab_feed.ingest import MESSAGES, Ingest
from features.lab_feed.catalog import BY_LOINC, TESTS
from features.lab_feed.synthetic import UNUSUAL, build_oru, generate_feed, level
from features.patient_record.record import PatientRecord
from features.patient_record.synthetic import CHILDREN
from service_db_api.config import settings
from service_db_api.db.memory import MemoryStore

WHEN = datetime(2024, 3, 5, 10, 0, tzinfo=timezone.utc)
HEMOGLOBIN, LEUKOCYTES = "718-7", "6690-2"


def oru(control_id="C1", order="F1", child=CHILDREN[1], values=None, **options):
    values = values or {HEMOGLOBIN: 9.8, LEUKOCYTES: 8.0}
    return build_oru(child, "CBC", control_id, order, WHEN, values, **options)


class Feed:
    def __init__(self, max_messages=300):
        self.store = MemoryStore(settings.SYNTHETIC_DATA_DIR)
        self.record = PatientRecord(self.store)
        self.ingest = Ingest(self.record, max_messages)

    async def send(self, *messages):
        return [await self.ingest.process(message) for message in messages]

    async def hemoglobin(self, order="F1"):
        return next(r for r in await self.record.order(order) if HEMOGLOBIN in str(r["resource"]["code"]))


def run(check, **options):
    async def start():
        feed = Feed(**options)
        await feed.store.connect()
        await check(feed)

    asyncio.run(start())


def test_reads_repeats_escapes_and_custom_separators():
    message = Message(oru(child=CHILDREN[4], values={LEUKOCYTES: "a|b\\c"}))
    ids = message.repeats(message.first("PID").field(3))
    assert [message.component(i, 5) for i in ids] == ["MR", "PI"]
    assert message.unescape(message.first("OBX").field(5)) == "a|b\\c"
    assert message.unescape("A\\T\\B\\S\\C\\R\\D\\E\\\\F\\\\X4142\\\\.br\\") == "A&B^C~D\\|AB\n"
    assert Message("MSH$%*!@$LAB\rPID$1$$X%Y").component(Message("MSH$%*!@$LAB").component_mark + "Z", 2) == "Z"


@pytest.mark.parametrize("text", ["hello", "MSH|^", "MSH|^|LABSYS|DEMO", ""])
def test_refuses_text_that_is_not_hl7(text):
    with pytest.raises(Hl7Error):
        Message(text)


@pytest.mark.parametrize("text, expected", [
    ("20240305102030", "2024-03-05T10:20:30+00:00"),
    ("20240305102030.123-0500", "2024-03-05T15:20:30+00:00"),
    ("202403050020+0530", "2024-03-04T18:50:00+00:00"),
    ("2024", "2024-01-01T00:00:00+00:00"),
    ("20240231", None),
    ("20240305-", None),
    ("garbage", None),
])
def test_times_with_offsets(text, expected):
    parsed = parse_time(text)
    assert (parsed and parsed.isoformat()) == expected


def test_stores_results_as_observations():
    async def check(feed):
        [outcome] = await feed.send(oru())
        assert outcome.ack_code == "AA" and "\rMSA|AA|C1" in outcome.ack
        stored = await feed.hemoglobin()
        assert stored["mrn"] == "MRN1002"
        assert stored["resource"]["valueQuantity"] == {
            "value": 9.8, "unit": "g/dL", "system": "http://unitsofmeasure.org", "code": "g/dL"
        }
        assert stored["resource"]["interpretation"][0]["coding"][0]["code"] == "L"  # Below 11.5
        assert stored["resource"]["referenceRange"][0]["high"]["value"] == 15.5

    run(check)


def test_duplicates_and_corrections():
    async def check(feed):
        corrected = oru("C2", status="C", values={HEMOGLOBIN: 12.0})
        outcomes = await feed.send(oru(), oru(), corrected, corrected, oru("C3"))
        assert [o.status for o in outcomes] == ["processed", "duplicate", "processed", "duplicate", "error"]
        assert "already final" in outcomes[-1].error
        assert len(await feed.record.order("F1")) == 2
        stored = await feed.hemoglobin()
        assert (stored["version"], stored["resource"]["status"]) == (2, "corrected")
        assert stored["resource"]["valueQuantity"]["value"] == 12.0
        assert stored["previous"][0]["valueQuantity"]["value"] == 9.8

    run(check)


@pytest.mark.parametrize("change, code, reason", [
    (lambda m: m.replace("|9.8|", "|abc|"), "AE", "not numeric"),
    (lambda m: m.replace("|9.8|", "|nan|"), "AE", "not numeric"),
    (lambda m: m.replace("718-7", "99999-9"), "AE", "unknown test code"),
    (lambda m: m.replace("|g/dL|", "|mg/dL|"), "AE", "unit"),
    (lambda m: "\r".join(line for line in m.split("\r") if not line.startswith("PID")), "AE", "PID"),
    (lambda m: m.replace("MRN1002^", "MRN 1002<b>^"), "AE", "aren't allowed"),
    (lambda m: m.replace("20120730", "20120731"), "AE", "Birth date does not match"),
    (lambda m: m.replace("ORU^R01^ORU_R01", "ADT^A01"), "AR", "Unsupported message type"),
    (lambda m: m.replace("|C2|", "||"), "AR", "control id"),
    (lambda m: "not hl7", "AR", "MSH"),
])
def test_a_bad_message_changes_only_the_log(change, code, reason):
    async def check(feed):
        await feed.send(oru())
        before = await feed.store.find("fhir_observations"), await feed.store.find("fhir_patients")
        # The bad part comes after a good result, which must not be stored either
        [outcome] = await feed.send(change(oru("C2", "F2")))
        assert outcome.ack_code == code and reason in outcome.error
        assert f"MSA|{code}|" in outcome.ack and "\rERR|" in outcome.ack
        assert (await feed.store.find("fhir_observations"), await feed.store.find("fhir_patients")) == before
        assert await feed.store.count(MESSAGES, {"status": "error"}) == 1
        assert await feed.store.count("record_locks") == 0

    run(check)


def test_an_order_cannot_move_to_another_patient():
    async def check(feed):
        _, outcome = await feed.send(oru(), oru("C2", child=CHILDREN[0], status="C"))
        assert "belongs to a different patient" in outcome.error

    run(check)


def test_a_message_interrupted_halfway_can_be_sent_again():
    async def check(feed):
        add, calls = feed.record.add, []

        async def fail_second(*args, **kwargs):
            calls.append(1)
            if len(calls) == 2:
                raise ConnectionError("store went away")
            return await add(*args, **kwargs)

        feed.record.add = fail_second
        with pytest.raises(ConnectionError):
            await feed.send(oru())
        [outcome] = await feed.send(oru())
        assert outcome.status == "processed"
        assert len(await feed.record.order("F1")) == 2

    run(check)


def test_old_live_messages_are_dropped_with_their_results():
    async def check(feed):
        await feed.send(*(oru(f"C{n}", f"F{n}") for n in range(5)))
        assert await feed.store.count(MESSAGES) == 3
        assert await feed.store.count("fhir_observations") == 6
        assert await feed.record.order("F0") == []

    run(check, max_messages=3)


def test_mllp_splits_joins_and_limits_messages():
    async def check():
        async def handle(raw):
            if raw == "crash":
                raise RuntimeError("no")
            return f"got {raw}"

        async with mllp.listen(handle, 0, max_bytes=20) as port:
            reader, writer = await asyncio.open_connection("127.0.0.1", port)
            # One message in three packets, split inside its end mark, then two in one packet with noise between
            for part in (b"\x0bfir", b"st\x1c", b"\r"):
                writer.write(part)
                await writer.drain()
                await asyncio.sleep(0.02)
            writer.write(b"\x0bsecond\x1c\rnoise\x0bthird\x1c\r\x0bcrash\x1c\r\x0blast\x1c\r")
            answers = [(await reader.readuntil(b"\x1c\r"))[1:-2].decode() for _ in range(5)]
            assert answers[:3] == ["got first", "got second", "got third"]
            assert "MSA|AE" in answers[3] and answers[4] == "got last"
            writer.write(b"\x0b" + b"x" * 21)
            assert b"MSA|AR" in await reader.read()  # Then the connection closes
            writer.close()

    asyncio.run(check())


def test_the_synthetic_feed_is_always_the_same_size():
    messages = generate_feed(datetime.now(timezone.utc))
    assert len(messages) == 57 and len(set(messages)) == 56


def test_the_histories_are_calm_apart_from_what_is_unusual_on_purpose():
    """#109: values jumped about at random, which no real history does."""
    values = {}
    for message in generate_feed(datetime(2026, 12, 24, 15, tzinfo=timezone.utc)):
        lines = [line.split("|") for line in message.split("\r")]
        mrn = next((line[3].split("^")[0] for line in lines if line[0] == "PID"), None)
        for line in lines if mrn else ():
            if line[0] == "OBX" and line[2] == "NM" and not lines[2][3].startswith(("FCORR", "FBAD")):
                values.setdefault((mrn, line[3].split("^")[0]), []).append(float(line[5]))
    assert set(UNUSUAL) <= set(values) and len(values) == len(CHILDREN) * len(TESTS)
    for (mrn, loinc), found in values.items():
        test, child = BY_LOINC[loinc], next(c for c in CHILDREN if c.mrn == mrn)
        planned = set(UNUSUAL.get((mrn, loinc), {}).values())
        assert not planned or planned & set(found)  # It has a result on such a day
        near = 0.16 * (test.high - test.low)  # Two times WANDER, and rounding
        assert all(abs(v - level(child, test)) <= near and test.low <= v <= test.high for v in found if v not in planned)
    falling = values["MRN1004", "718-7"]
    assert falling == sorted(falling, reverse=True) and min(falling) >= BY_LOINC["718-7"].low


def test_feed_loads_through_mllp_at_startup(target):
    report = target.db("/lab-feed/report").json()
    assert report["totals"] == {"all": 57, "processed": 51, "error": 5, "duplicate": 1}
    assert sorted(r["ack_code"] for r in report["reasons"]) == ["AE", "AE", "AE", "AR", "AR"]
    assert sum(h["processed"] + h["error"] + h["duplicate"] for h in report["hours"]) == 57
    assert len(report["recent"]) == 15 and "raw" not in report["recent"][0]
    assert report["timing"]["average_delay_s"] > 0


def test_samples_go_through_the_feed(target):
    sent = target.send("/lab-feed/samples").json()
    assert sent == {"sent": 5, "answers": {"AA": 4, "AE": 1}}
    assert target.db("/lab-feed/report").json()["totals"] == {
        "all": 62, "processed": 54, "error": 6, "duplicate": 2
    }


def test_samples_for_one_child_take_no_outside_text(target):
    def results():
        labs = target.db("/patient-record/patients/MRN1003").json()["labs"]
        return sum(len(test["results"]) for test in labs)

    before = results()
    assert target.send("/lab-feed/samples?patient=MRN1003").json()["sent"] == 1
    assert results() - before in (4, 7)
    for other in ("P000123", "MRN1003|x", ""):
        assert target.send(f"/lab-feed/samples?patient={other}").status_code == 400


def test_samples_are_rate_limited(db_client, monkeypatch):
    monkeypatch.setattr("features.lab_feed.settings.SAMPLES_MAX_PER_MINUTE", 1)
    assert db_client.post("/lab-feed/samples").status_code == 200
    assert db_client.post("/lab-feed/samples").status_code == 429
