"""Synthetic lab messages: the scripted feed loaded at startup, and the samples visitors can send."""
import itertools
import math
import random
import re
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Dict, List, Optional, Union

from features.lab_feed.catalog import BMP, BY_LOINC, CBC, PANELS, TESTS, Test
from features.lab_feed.hl7 import format_time
from features.patient_record.synthetic import CHILDREN, Child

Random = Callable[[], float]
WANDER = 0.06  # Of the width of a test's range: how far an ordinary result lies from the child's level (standard deviation)

# On purpose, so that the pages, the lab review and the chat have something to show. Everything else is calm
LEVELS = {("MRN1001", "2823-3"): 4.2, ("MRN1003", "718-7"): 12.9}  # Fits the corrected and the repeated result below
UNUSUAL = {  # (child, test): {days ago, where that day has a result: value}
    ("MRN1001", "6690-2"): {1: 15.1, 0: 16.4},  # Mateo: leukocytes high, as in an infection
    ("MRN1002", "2951-2"): {0: 133.4},  # Chidi: sodium a little low today
    ("MRN1003", "2345-7"): {2: 131},  # Linh: glucose high once, and fine since
    ("MRN1004", "718-7"): {6: 14.6, 5: 14.3, 4: 13.9, 3: 13.4, 2: 13, 1: 12.4, 0: 11.9},  # Harper: falls slowly, and is never out of range
    ("MRN1004", "4544-3"): {6: 42.9, 5: 42, 4: 40.9, 3: 39.5, 2: 38.3, 1: 36.8, 0: 35.3},  # The same, as the two go together
    ("MRN1005", "1963-8"): {4: 17.6, 3: 18.8},  # Sam: bicarbonate low, then back
}


def seeded_random(seed: int) -> Random:
    """The same numbers every time, so the feed always has the same messages."""
    state = seed

    def next_number() -> float:
        nonlocal state
        state = (state * 1664525 + 1013904223) % 4294967296
        return state / 4294967296

    return next_number


def _escape(text: str) -> str:
    # The escape mark goes first, so that the escapes themselves aren't escaped
    for mark, code in (("\\", "E"), ("|", "F"), ("^", "S"), ("&", "T"), ("~", "R")):
        text = text.replace(mark, f"\\{code}\\")
    return text


def build_oru(
    child: Child, panel: str, control_id: str, order: str, observed: datetime,
    values: Dict[str, Union[float, str]], sent: Optional[datetime] = None, status: str = "F",
) -> str:
    code, panel_name = PANELS[panel]
    lines = [
        f"MSH|^~\\&|LABSYS|DEMOLAB|LABFEED|DEMO|{format_time(sent or observed)}||ORU^R01^ORU_R01|{control_id}|P|2.5.1",
        f"PID|1||{child.mrn}^^^DEMO^MR~OLD{child.mrn[3:]}^^^LEGACY^PI||{_escape(child.family)}^{_escape(child.given)}"
        f"||{child.birth_date.replace('-', '')}|{child.sex}",
        f"OBR|1||{order}^DEMOLAB|{code}^{panel_name}^LN|||{format_time(observed)}",
    ]
    tests = [test for test in TESTS if test.panel == panel and test.loinc in values]
    for number, test in enumerate(tests, 1):
        value = values[test.loinc]
        kind, shown = ("ST", _escape(value)) if isinstance(value, str) else ("NM", f"{value:g}")
        lines.append(
            f"OBX|{number}|{kind}|{test.loinc}^{_escape(test.name)}^LN||{shown}|{_escape(test.unit)}|"
            f"{test.low:g}-{test.high:g}||||{status}|||{format_time(observed)}"
        )
    return "\r".join(lines)


def _round(value: float, test: Test) -> float:
    return round(value, 2 if test.high - test.low < 1 else 1)  # Creatinine's whole range is 0.6 wide


def level(child: Child, test: Test) -> float:
    """Where this child's results of a test usually lie. The same every time."""
    known = LEVELS.get((child.mrn, test.loinc))
    return known if known is not None else test.low + (test.high - test.low) * random.Random(f"{child.mrn} {test.loinc}").uniform(0.3, 0.7)


def usual(child: Child, test: Test, rng: Any = random) -> float:
    """An ordinary result: near the child's own level, as in real histories, where values change by a few percent of the range."""
    width = test.high - test.low
    return _round(level(child, test) + width * max(-2, min(2, rng.gauss(0, 1))) * WANDER, test)


def _outside(test: Test) -> float:
    """A result that is out of its range by a tenth to a half of the range's width."""
    distance = (test.high - test.low) * random.uniform(0.1, 0.5)
    return _round(random.choice((test.low - distance, test.high + distance)), test)


def generate_feed(now: datetime, seed: int = 62060) -> List[str]:
    """A week of results plus the awkward cases of a real feed: 57 messages, 5 of them bad and 1 sent twice.

    The seed was looked for: it gives 47 panels, and results on the days that UNUSUAL needs.
    """
    rand, rng = seeded_random(seed), random.Random(seed)  # When there are results, and which
    stamp = f"{int(now.timestamp() * 1000):X}"
    numbers = itertools.count(1)

    def control_id() -> str:
        return f"MSG{stamp}{next(numbers):04d}"

    messages = []
    for days_ago in range(6, -1, -1):
        for child in CHILDREN:
            for panel in (CBC, BMP):
                if rand() < 0.45:
                    continue
                observed = now - timedelta(days=days_ago, hours=math.floor(rand() * 6), minutes=30)
                values = {test.loinc: usual(child, test, rng) for test in TESTS if test.panel == panel}
                values |= {loinc: days[days_ago] for (mrn, loinc), days in UNUSUAL.items()
                           if mrn == child.mrn and loinc in values and days_ago in days}
                sent = now - timedelta(milliseconds=2000 + math.floor(rand() * 60000))
                new_id = control_id()
                messages.append(build_oru(child, panel, new_id, f"F{new_id}", observed, values, sent))

    mateo, linh, harper = CHILDREN[0], CHILDREN[2], CHILDREN[3]
    hour_ago = now - timedelta(hours=1)
    # A wrong result and its correction
    messages.append(build_oru(mateo, BMP, control_id(), "FCORR1", hour_ago, {"2823-3": 6.9, "2951-2": 139}))
    messages.append(build_oru(mateo, BMP, control_id(), "FCORR1", hour_ago, {"2823-3": 4.1}, status="C"))
    # The same message sent twice
    messages += [build_oru(linh, CBC, "DUPCTL1", "FDUP1", hour_ago, {"718-7": 12.9})] * 2
    # Text instead of a number, with every kind of escape
    messages.append(build_oru(harper, CBC, control_id(), "FESC1", hour_ago,
                              {"6690-2": "Hemolyzed \\ sample | recollect"}))
    # Bad messages
    good = build_oru(mateo, CBC, "GOOD", "FBAD1", hour_ago, {"718-7": 13.1})

    def bad(old: str, new: str) -> str:
        return good.replace("GOOD", control_id()).replace(old, new)

    messages += [
        bad("|13.1|", "|abc|"),
        bad("718-7", "99999-9"),
        re.sub(r"PID[^\r]*\r", "", bad("", "")),
        bad("ORU^R01^ORU_R01", "ADT^A01"),
        "this is not an HL7 message",
    ]
    return messages


def sample_for(child: Child, now: Optional[datetime] = None) -> List[str]:
    """One new panel for a child, with one result outside its range."""
    now = now or datetime.now(timezone.utc)
    panel = random.choice((CBC, BMP))
    values = {test.loinc: usual(child, test) for test in TESTS if test.panel == panel}
    unusual = random.choice(list(values))
    values[unusual] = _outside(BY_LOINC[unusual])
    new_id = uuid.uuid4().hex[:16].upper()
    return [build_oru(child, panel, f"SMP{new_id}", f"S{new_id}", now - timedelta(minutes=5), values,
                      now - timedelta(seconds=2))]


def sample_batch() -> List[str]:
    """A result, its correction, the correction sent twice, another child's result, and a bad message."""
    now = datetime.now(timezone.utc)
    child, other = random.sample(CHILDREN, 2)
    new_id = uuid.uuid4().hex[:16].upper()
    observed, sent = now - timedelta(minutes=5), now - timedelta(seconds=2)
    potassium = {"2823-3": usual(child, BY_LOINC["2823-3"])}
    first = build_oru(child, BMP, f"SMP{new_id}A", f"S{new_id}", observed, {"2823-3": 6.8, "2951-2": 140}, sent)
    corrected = build_oru(child, BMP, f"SMP{new_id}B", f"S{new_id}", observed, potassium, sent, status="C")
    bad = build_oru(child, CBC, f"SMP{new_id}C", f"S{new_id}X", observed, {"718-7": 12.5}, sent)
    return [first, corrected, corrected, *sample_for(other, now), bad.replace("|12.5|", "|pending|")]
