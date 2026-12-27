"""A lab message, read and checked by the lab feed's own rules (features/lab_feed)."""
import math
import re
from typing import Any, Dict, List, Tuple

from features.lab_feed.hl7 import Hl7Error, Message
from features.lab_feed.ingest import Rejected, read_report

LONGEST_VALUE = 1000  # Characters between two separators. The lab feed's number pattern is slow on a very long run of digits


def read_message(raw: str) -> Tuple[Dict[str, Any], List[Dict[str, str]]]:
    """What the message says, and what's wrong with it. The rules stop at the first thing that's wrong."""
    def wrong(where: str, text: str) -> Tuple[Dict[str, Any], List[Dict[str, str]]]:
        return {}, [{"where": where, "text": text}]

    try:
        message = Message(raw)
        marks = message.separator + message.component_mark + message.repeat_mark + message.subcomponent_mark + "\r\n"
        if any(len(part) > LONGEST_VALUE for part in re.split(f"[{re.escape(marks)}]", raw)):
            return wrong("message", f"A value is longer than {LONGEST_VALUE} characters")
        if len(message.all("MSH")) != 1:
            return wrong("MSH", "A record is one message, with one MSH segment")
        report = read_report(message)
    except Hl7Error as error:
        return wrong("MSH", str(error))
    except Rejected as error:
        found = re.match(r"(OBX-[^:]{1,40}|[A-Z]{2}[A-Z0-9]-[0-9]{1,2}|[A-Z]{2}[A-Z0-9])(?=[: ])", str(error))
        where = found[1] if found else "message"
        return wrong(where, str(error).removeprefix(f"{where}: "))
    except Exception:  # Outside text: whatever else goes wrong, it's the message's fault
        return wrong("message", "The message can't be read")

    results = []
    for result in report.results:
        if not all(math.isfinite(number) for number in (result.value or 0, result.low, result.high)):
            return wrong(f"OBX-{result.set_id}", "A number is too large")
        results.append({
            "set_id": result.set_id, "loinc": result.test.loinc, "name": result.test.name, "unit": result.test.unit,
            "value": result.value, "text": result.text, "low": result.low, "high": result.high, "flag": result.flag,
            "corrected": result.corrected, "at": result.at,
        })
    return {
        "control_id": report.control_id, "mrn": report.mrn, "family": report.family, "given": report.given,
        "birth_date": report.birth_date, "sex": report.sex, "order": report.order, "panel": report.panel, "results": results,
    }, []
