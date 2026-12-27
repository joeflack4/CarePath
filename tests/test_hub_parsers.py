"""The data hub without a database: telling files apart, cutting them up, the three readers, the FHIR and the samples."""
import time
from datetime import date, timedelta

import pytest

from features.lab_feed.synthetic import build_oru
from features.patient_record.synthetic import CHILDREN
from service_hub import eligibility, fhir, hl7, intake, kafka, samples, steps, x12
from service_hub.settings import Settings


def records_of(kind, what="good"):
    return intake.split(kind, samples.sample(kind, what)[1], 200)


def wheres(found):
    return [reason["where"] for reason in found["reasons"]]


@pytest.mark.parametrize("kind", intake.KINDS)
def test_good_samples_are_told_apart_cut_up_and_valid(kind):
    name, text = samples.sample(kind, "good")
    assert intake.detect(text) == intake.detect("\ufeff\r\n" + text) == kind
    found = [steps.check(kind, raw) for raw in records_of(kind)]
    assert [f["reasons"] for f in found] == [[]] * len(found)
    assert all(f["record_key"] and f["content_hash"] and f["summary"] for f in found)


def test_samples_have_new_keys_every_time():
    for kind in intake.KINDS:
        first, second = ({steps.check(kind, raw)["record_key"] for raw in records_of(kind)} for _ in range(2))
        assert not first & second


def test_the_mistakes_are_found_and_the_rest_passes():
    assert [wheres(steps.check("hl7", raw)) for raw in records_of("hl7", "mistakes")] == [[], ["OBX-1"], ["OBX-1"]]
    assert [wheres(steps.check("eligibility", raw)) for raw in records_of("eligibility", "mistakes")] == [
        [], ["birth_date"], ["coverage_end"], ["member_id"], []]
    claims = [steps.check("claim", raw) for raw in records_of("claim", "mistakes")]
    assert [wheres(c) for c in claims] == [[], ["CLM02"], [], ["NM1*85 NM109"]]
    assert claims[2]["parsed"]["mrn"] == "MRN1OO3"  # Passes here: only dbt knows that nobody has it


def test_nothing_that_is_none_of_the_three():
    assert intake.detect("hello, world") is None
    for text in ("", "  \n ", "member_id,payer_id\n"):
        with pytest.raises(intake.IntakeError) as refused:
            intake.split("eligibility", text, 10)
        assert refused.value.status == 422
    with pytest.raises(intake.IntakeError) as refused:
        intake.split("hl7", "MSH|1\nMSH|2\nMSH|3", 2)
    assert refused.value.status == 413
    with pytest.raises(intake.IntakeError) as refused:
        intake.split("hl7", "MSH|" + "x" * intake.MAX_RECORD_CHARS, 2)
    assert refused.value.status == 413
    with pytest.raises(intake.IntakeError, match="quote"):
        intake.split("eligibility", 'member_id,payer_id\n"open', 10)


def test_nul_and_half_characters_are_replaced():
    assert intake.split("hl7", "MSH|a\x00b\ud800", 2) == ["MSH|a\ufffdb?"]
    assert intake.clean_all({"a": ["b\x00"]}) == {"a": ["b\ufffd"]}


def test_csv_rows_keep_their_own_text_with_the_header():
    text = 'member_id,payer_id,plan_name\r\n1,P,"a, b"\r\n\r\n2,P,"two\nlines"\r\n'
    assert intake.split("eligibility", text, 10) == [
        'member_id,payer_id,plan_name\n1,P,"a, b"', 'member_id,payer_id,plan_name\n2,P,"two\nlines"']


def test_eligibility_names_every_wrong_field():
    header = ",".join(eligibility.COLUMNS)
    found = steps.check("eligibility", f"{header}\n,MRN 1,,X,2019-02-30,Z,P1,,Plan,,2024-05-01,2024-04-01,maybe")
    assert wheres(found) == ["member_id", "mrn", "first_name", "payer_name", "sex", "status", "birth_date", "coverage_end"]
    assert found["record_key"] is None
    assert wheres(steps.check("eligibility", "member_id,mrn\n1,2")) == ["header"]
    assert wheres(steps.check("eligibility", f"{header}\n1,2")) == ["row"]
    assert wheres(steps.check("eligibility", f"{header}\na\nb")) == ["row"]
    tomorrow = (date.today() + timedelta(days=1)).isoformat()
    assert wheres(steps.check("eligibility", f"{header}\n1,M1,A,B,{tomorrow},F,P1,Pay,Plan,,2024-01-01,,active")) == ["birth_date"]


def claim():
    return records_of("claim")[0]


def test_claim_as_fhir():
    found = steps.check("claim", claim())
    patient_free = fhir.claim_resources(found["parsed"], found["record_key"])
    assert [r["resourceType"] for r in patient_free] == ["Claim"]
    resource = patient_free[0]
    served = (date.today() - timedelta(days=3)).isoformat()
    assert resource["id"].startswith("clm-") and len(resource["id"]) == 28
    assert resource["status"] == "active" and resource["use"] == "claim"
    assert resource["type"]["coding"][0]["code"] == "professional"
    assert resource["identifier"][0]["value"] == found["parsed"]["claim_number"]
    assert resource["patient"] == {"reference": "Patient/MRN1001"}
    assert resource["insurer"]["identifier"]["value"] in dict(samples.PAYERS)
    assert x12.npi_is_valid(resource["provider"]["identifier"]["value"])
    assert resource["billablePeriod"] == {"start": served, "end": served}
    assert [d["diagnosisCodeableConcept"]["coding"][0]["code"] for d in resource["diagnosis"]] == ["J02.9", "R50.9"]
    assert [(i["sequence"], i["productOrService"]["coding"][0]["code"], i["servicedDate"], i["quantity"]["value"], i["net"]["value"])
            for i in resource["item"]] == [(1, "99213", served, 1.0, 125.0), (2, "87880", served, 1.0, 22.5)]
    assert resource["total"]["value"] == sum(i["net"]["value"] for i in resource["item"]) == 147.5
    assert resource["priority"] and resource["created"] and resource["insurance"][0]["coverage"]


def test_coverage_and_lab_results_as_fhir():
    found = steps.check("eligibility", records_of("eligibility")[0])
    person, coverage = fhir.coverage_resources(found["parsed"], found["record_key"])
    assert person["resourceType"] == "Patient" and person["id"] == "MRN1001" and person["birthDate"] == "2019-03-14"
    assert coverage["id"].startswith("cov-") and coverage["status"] == "active"
    assert coverage["beneficiary"]["reference"] == "Patient/MRN1001"
    assert coverage["payor"][0]["identifier"]["value"] and coverage["payor"][0]["display"]
    assert coverage["subscriberId"] == found["parsed"]["member_id"] and set(coverage["period"]) == {"start"}
    found = steps.check("hl7", records_of("hl7")[0])
    person, first, *_ = fhir.lab_resources(found["parsed"])
    assert first["id"].startswith("lab-") and first["status"] == "final" and first["valueQuantity"]["value"] is not None
    assert first["subject"]["reference"] == f"Patient/{person['id']}" and first["code"]["coding"][0]["code"] and first["effectiveDateTime"]


@pytest.mark.parametrize("old, new, where", [
    ("SE*", "SE*9", "SE01"),
    ("GE*1*", "GE*2*", "GE01"),
    ("IEA*1*", "IEA*1*9", "IEA02"),
    ("ST*837", "ST*835", "ST01"),
    ("CLM*", "XXX*", "CLM"),
    ("*11:B:1*", "*11:B:5*", "CLM05-3"),
    ("D8*2019", "D8*2099", "DMG02"),
    ("ABK:J029", "ABK:12", "HI01-2"),
    ("HC:99213", "HC:9x", "SV101 (line 1)"),
    ("*UN*1***1", "*UN*0***9", "SV104 (line 1)"),
    ("DTP*472*D8*2", "DTP*472*D8*X", "DTP03 (line 1)"),
    ("REF*EA*MRN1001", "REF*EA*no spaces", "REF02"),
])
def test_claim_messages_name_the_segment_and_element(old, new, where):
    text = claim().replace(old, new, 1)
    assert where in wheres(steps.check("claim", text))


def test_claim_counts_in_words_and_every_problem_at_once():
    text = claim()
    said = int(text.split("SE*")[1].split("*")[0])
    found = steps.check("claim", text.replace(f"SE*{said}*", "SE*23*"))
    assert found["reasons"] == [{"where": "SE01", "text": f"The count says 23 segments, but there are {said}"}]
    found = steps.check("claim", text.replace("*147.50*", "*1.00*").replace("*XX*", "*XY*").replace("REF*EA", "REF*XX"))
    assert set(wheres(found)) == {"CLM02", "NM1*85 NM108", "REF*EA"}


def test_claim_delimiters_come_from_the_isa_segment():
    text = claim().replace("~", "!").replace("*", "|").replace(":", ">")
    assert steps.check("claim", text)["reasons"] == []
    for bad in ("ISA", "ISA*1*2", "ISAx" + "x" * 30, claim()[:105].replace(":", "*")):
        assert wheres(steps.check("claim", bad)) == ["ISA"]


def test_a_file_of_several_claims_and_the_envelope_counts():
    one = [x12.read(raw).segments for raw in records_of("claim")]
    body = [segment for segments in one for segment in segments[2:-2]]
    interchange = x12.read(records_of("claim")[0])
    together = interchange.text([*one[0][:2], *body, ["GE", "3", one[0][-2][2]], one[0][-1]])
    cut = intake.split("claim", together, 10)
    assert len(cut) == 3 and [steps.check("claim", raw)["reasons"] for raw in cut] == [[]] * 3
    wrong = intake.split("claim", together.replace("GE*3*", "GE*7*"), 10)
    assert all(wheres(steps.check("claim", raw)) == ["GE01"] for raw in wrong)


@pytest.mark.parametrize("npi, valid", [("1234567893", True), ("1234567890", False), ("123456789", False), ("abcdefghij", False)])
def test_npi_check_digit(npi, valid):
    assert x12.npi_is_valid(npi) is valid


def message(values=None, **options):
    from datetime import datetime, timezone

    return build_oru(CHILDREN[0], "CBC", "C1", "F1", datetime(2024, 3, 5, tzinfo=timezone.utc), values or {"718-7": 12.0}, **options)


def test_lab_messages_by_the_lab_feeds_rules():
    assert steps.check("hl7", message())["parsed"]["results"][0]["value"] == 12.0
    assert wheres(steps.check("hl7", "not a message")) == ["MSH"]
    assert wheres(steps.check("hl7", message().replace("ORU^R01", "ADT^A01"))) == ["message"]
    assert wheres(steps.check("hl7", message().replace("MRN1001^^^DEMO^MR~OLD1001^^^LEGACY^PI", ""))) == ["PID-3"]
    found = steps.check("hl7", message().replace("|12|", "|abc|"))
    assert found["reasons"] == [{"where": "OBX-1", "text": 'value "abc" is not numeric'}]
    assert wheres(steps.check("hl7", message() + "\n" + message())) == ["MSH"]
    assert steps.check("hl7", message({"718-7": "a\\b"}).replace("\\E\\", "\\X00\\"))["parsed"]["results"][0]["text"] == "a\ufffdb"


def test_long_runs_of_digits_are_refused_quickly():
    started = time.monotonic()
    assert wheres(hl7_check := steps.check("hl7", message().replace("|12|", "|" + "9" * 40_000 + "x|"))) == ["message"], hl7_check
    assert wheres(steps.check("hl7", message().replace("|12|", "|" + "9" * 900 + "|"))) == ["OBX-1"]
    assert time.monotonic() - started < 2


def test_the_patient_for_the_key_of_a_message():
    for kind in intake.KINDS:
        assert intake.patient_of(kind, records_of(kind)[0]).startswith("MRN")
    assert intake.patient_of("claim", "rubbish") == intake.patient_of("eligibility", '"') == ""


def test_the_key_must_be_long():
    with pytest.raises(ValueError) as refused:
        Settings(HUB_DATABASE_URL="postgresql://localhost/x", HUB_APP_KEY="short-secret")
    assert "short-secret" not in str(refused.value)


def test_memory_kafka_keeps_offsets():
    broker = kafka.MemoryKafka()
    assert broker.publish("intake.hl7", [("ws:a", b"1"), ("ws:b", b"2")])[0]
    batch = broker.take("intake.hl7", "g")
    assert len(batch.messages) == 2 and broker.size("intake.hl7", "g") == (2, 2)
    batch.commit()
    assert not broker.take("intake.hl7", "g").messages and broker.size("intake.hl7", "g") == (2, 0)
    assert [m.value for m in broker.newest("intake.hl7", 5, "ws:a")] == [b"1"]


def refused(kind, text, *limits):
    started = time.monotonic()
    with pytest.raises(intake.IntakeError) as error:
        intake.split(kind, text, *(limits or (200,)))
    assert time.monotonic() - started < 2
    return error.value.status, str(error.value)


def test_cutting_stops_at_the_first_record_too_many():
    header = "member_id,payer_id," + "x" * 1900
    assert refused("eligibility", header + "\n" + "1\n" * 60_000) == (413, "A file can have at most 200 records")
    assert refused("hl7", "MSH|\n" * 40_000)[0] == 413
    one = records_of("claim")[0].split("\n")
    transaction = "\n".join(one[2:-2])
    assert refused("claim", "\n".join([*one[:2], *[transaction] * 201, *one[-2:]]))[0] == 413
    assert refused("claim", (records_of("claim")[0] + "\n") * 201)[0] == 413


def test_a_long_header_or_envelope_is_refused_before_it_is_copied():
    assert refused("eligibility", "member_id,payer_id," + "x" * 2000 + "\n1,2")[0] == 422
    text = records_of("claim")[0]
    for segment in ("GS*HC*", "GE*1*", "IEA*1*"):
        status, words = refused("claim", text.replace(segment, segment + "x" * 2000 + "*", 1))
        assert status == 422 and "envelope" in words


def test_all_records_together_have_a_limit():
    header = "member_id,payer_id," + "x" * 1900
    text = header + "\n" + "1\n" * 200
    assert len(intake.split("eligibility", text, 200)) == 200  # 385,000 bytes
    assert refused("eligibility", text, 200, 100_000) == (413, "The file's records are too large together")
    assert refused("hl7", "MSH|" + "é" * 40, 5, 60)[0] == 413  # Bytes, not characters
    name, sample = samples.sample("eligibility", "good")
    assert len(intake.split("eligibility", sample, 200, 3 * len(sample.encode()))) == 7


def test_a_look_at_a_topic_keeps_only_its_own_newest_messages(monkeypatch):
    from datetime import datetime, timezone

    monkeypatch.setattr(kafka, "HELD_BYTES", 100)
    look = kafka.Newest("ws:")
    for offset in range(20):
        at = datetime(2026, 1, 1, 0, offset, tzinfo=timezone.utc)
        look.add(kafka.Message(0, offset, at, "ws:a", b"x" * 30))
        look.add(kafka.Message(1, offset, at, "other:a", b"x" * 1000))
    assert look.held == 90 and [m.offset for m in look.newest(10)] == [19, 18, 17]
    assert kafka.SCAN <= 200
