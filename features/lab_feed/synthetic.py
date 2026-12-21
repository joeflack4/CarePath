"""Made-up lab messages: the feed loaded at startup, and the batches visitors can send."""
import math
import random
from datetime import datetime, timedelta
from typing import NamedTuple, Optional

from features.lab_feed.catalog import PANELS, TESTS
from features.lab_feed.hl7 import escape, format_time


class Patient(NamedTuple):
    mrn: str
    family: str
    given: str
    birth: str
    sex: str


PATIENTS = (
    Patient("MRN1001", "Rivera", "Mateo", "20190314", "M"),
    Patient("MRN1002", "Okafor", "Chidi", "20120730", "M"),
    Patient("MRN1003", "Nguyen", "Linh", "20160102", "F"),
    Patient("MRN1004", "Ross-Wu", "Harper", "20210521", "F"),
    Patient("MRN1005", "O'Neil", "Sam", "20100909", "M"),
)
HEMOGLOBIN, POTASSIUM, SODIUM, LEUKOCYTES = "718-7", "2823-3", "2951-2", "6690-2"


def build_message(
    patient: Patient, panel: str, control_id: str, order: str, observed: datetime, values: dict,
    sent: Optional[datetime] = None, status: str = "F",
) -> str:
    """An ORU^R01 message. Numbers are sent as NM and text as ST."""
    code, name = PANELS[panel]
    lines = [
        f"MSH|^~\\&|LABSYS|DEMOLAB|LABFEED|DEMO|{format_time(sent or observed)}||ORU^R01^ORU_R01|{control_id}|P|2.5.1",
        f"PID|1||{patient.mrn}^^^DEMO^MR~OLD{patient.mrn[3:]}^^^LEGACY^PI||{escape(patient.family)}^"
        f"{escape(patient.given)}||{patient.birth}|{patient.sex}",
        f"OBR|1||{order}^DEMOLAB|{code}^{name}^LN|||{format_time(observed)}",
    ]
    for number, (loinc, value) in enumerate(values.items(), 1):
        test = TESTS[loinc]
        kind = "ST" if isinstance(value, str) else "NM"
        lines.append(
            f"OBX|{number}|{kind}|{loinc}^{escape(test.name)}^LN||{escape(str(value))}|{escape(test.unit)}|"
            f"{test.low}-{test.high}||||{status}|||{format_time(observed)}"
        )
    return "\r".join(lines)


def panel_values(panel: str, rand, abnormal_chance: float = 0.2) -> dict[str, float]:
    """A plausible value for each test in a panel, sometimes outside its reference range."""
    values = {}
    for test in TESTS.values():
        if test.panel != panel:
            continue
        span = test.high - test.low
        if rand() >= abnormal_chance:
            value = test.low + span * (0.1 + rand() * 0.8)
        elif rand() < 0.5:
            value = test.low - span * (0.1 + rand() * 0.4)
        else:
            value = test.high + span * (0.1 + rand() * 0.4)
        values[test.loinc] = math.floor(value * 10 + 0.5) / 10
    return values


def _repeatable_random(seed: int):
    """The same numbers on every start, so the feed always has the same shape."""

    def rand() -> float:
        nonlocal seed
        seed = (seed * 1664525 + 1013904223) % 2**32
        return seed / 2**32

    return rand


def startup_feed(now: datetime) -> list[str]:
    """A week of results, then the awkward cases a real feed has: 57 messages, 5 bad and 1 sent twice."""
    rand = _repeatable_random(42)
    messages: list[str] = []

    def build(patient, panel, order, observed, values, **options) -> str:
        control_id = f"MSG{int(now.timestamp()):X}{len(messages) + 1:04d}"
        return build_message(patient, panel, control_id, order, observed, values, **options)

    for days_ago in range(6, -1, -1):
        for patient in PATIENTS:
            for panel in PANELS:
                if rand() < 0.45:
                    continue
                observed = now - timedelta(days=days_ago, hours=math.floor(rand() * 6), minutes=30)
                values = panel_values(panel, rand)
                sent = now - timedelta(seconds=2 + math.floor(rand() * 60))
                messages.append(build(patient, panel, f"F{100001 + len(messages)}", observed, values, sent=sent))

    mateo, _, linh, harper, _ = PATIENTS
    recent = {"observed": now - timedelta(hours=1), "sent": now - timedelta(seconds=5)}
    # A result and its correction
    messages.append(build(mateo, "BMP", "FCORR1", values={POTASSIUM: 6.9, SODIUM: 139}, **recent))
    messages.append(build(mateo, "BMP", "FCORR1", values={POTASSIUM: 4.1}, status="C", **recent))
    # The same message twice
    messages += [build(linh, "CBC", "FDUP1", values={HEMOGLOBIN: 12.9}, **recent)] * 2
    # Text with characters that need escaping
    messages.append(
        build(harper, "CBC", "FESC1", values={LEUKOCYTES: "Hemolyzed \\ sample | recollect"}, **recent)
    )
    for damage in DAMAGE:
        messages.append(damage(build(mateo, "CBC", "FBAD1", values={HEMOGLOBIN: 13.1}, **recent)))
    return messages


# Ways to spoil a message that has one hemoglobin result of 13.1
DAMAGE = (
    lambda message: message.replace("|13.1|", "|abc|"),
    lambda message: message.replace(HEMOGLOBIN, "99999-9"),
    lambda message: "\r".join(line for line in message.split("\r") if not line.startswith("PID")),
    lambda message: message.replace("ORU^R01^ORU_R01", "ADT^A01"),
    lambda message: "this is not an HL7 message",
)


def sample_batch(now: datetime) -> list[tuple[str, str]]:
    """Five messages, each with a label: two results, a correction, a repeat and a bad one."""
    batch = f"S{random.getrandbits(48):012X}"
    first, second = random.sample(PATIENTS, 2)
    observed = now - timedelta(minutes=5)
    potassium = round(random.uniform(5.6, 6.4), 1)

    def build(number, patient, panel, values, **options) -> str:
        return build_message(
            patient, panel, f"{batch}-{number}", f"{batch}-{patient.mrn}", observed, values, sent=now, **options
        )

    blood_count = build(1, first, "CBC", panel_values("CBC", random.random))
    metabolic = build(2, second, "BMP", {**panel_values("BMP", random.random, 0), POTASSIUM: potassium})
    correction = build(3, second, "BMP", {POTASSIUM: round(potassium - 1.5, 1)}, status="C")
    bad = random.choice(DAMAGE)(build(4, first, "CBC", {HEMOGLOBIN: 13.1}))
    return [
        (f"Blood count for {first.given} {first.family}", blood_count),
        (f"Metabolic panel for {second.given} {second.family}, potassium {potassium} (high)", metabolic),
        (f"Correction: potassium for {second.given} {second.family} is {potassium - 1.5:.1f}", correction),
        ("The blood count again", blood_count),
        ("A damaged message", bad),
    ]
