"""Synthetic lab messages: the scripted feed loaded at startup, and the samples visitors can send."""
import itertools
import math
import random
import re
import uuid
from datetime import datetime, timedelta, timezone
from typing import Callable, Dict, List, Optional, Union

from features.lab_feed.catalog import BMP, BY_LOINC, CBC, PANELS, TESTS
from features.lab_feed.hl7 import format_time
from features.patient_record.synthetic import CHILDREN, Child

Random = Callable[[], float]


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


def _value(loinc: str, rand: Random, abnormal_chance: float = 0.2) -> float:
    """A believable value, sometimes outside the reference range."""
    test = BY_LOINC[loinc]
    span = test.high - test.low
    if rand() < abnormal_chance:
        low = rand() < 0.5
        distance = span * (0.1 + rand() * 0.4)
        value = test.low - distance if low else test.high + distance
    else:
        value = test.low + span * (0.1 + rand() * 0.8)
    return math.floor(value * 10 + 0.5) / 10


def _panel(panel: str, rand: Random) -> Dict[str, float]:
    return {test.loinc: _value(test.loinc, rand) for test in TESTS if test.panel == panel}


def generate_feed(now: datetime, seed: int = 42) -> List[str]:
    """A week of results plus the awkward cases of a real feed: 57 messages, 5 of them bad and 1 sent twice."""
    rand = seeded_random(seed)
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
                values = _panel(panel, rand)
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
    values = {test.loinc: _value(test.loinc, random.random, 0) for test in TESTS if test.panel == panel}
    unusual = random.choice(list(values))
    values[unusual] = _value(unusual, random.random, 1)
    new_id = uuid.uuid4().hex[:16].upper()
    return [build_oru(child, panel, f"SMP{new_id}", f"S{new_id}", now - timedelta(minutes=5), values,
                      now - timedelta(seconds=2))]


def sample_batch() -> List[str]:
    """A result, its correction, the correction sent twice, another child's result, and a bad message."""
    now = datetime.now(timezone.utc)
    child, other = random.sample(CHILDREN, 2)
    new_id = uuid.uuid4().hex[:16].upper()
    observed, sent = now - timedelta(minutes=5), now - timedelta(seconds=2)
    potassium = {"2823-3": _value("2823-3", random.random, 0)}
    first = build_oru(child, BMP, f"SMP{new_id}A", f"S{new_id}", observed, {"2823-3": 6.8, "2951-2": 140}, sent)
    corrected = build_oru(child, BMP, f"SMP{new_id}B", f"S{new_id}", observed, potassium, sent, status="C")
    bad = build_oru(child, CBC, f"SMP{new_id}C", f"S{new_id}X", observed, {"718-7": 12.5}, sent)
    return [first, corrected, corrected, *sample_for(other, now), bad.replace("|12.5|", "|pending|")]
