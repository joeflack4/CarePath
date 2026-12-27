"""Sample files to send: synthetic people, invented numbers, dates counted from today, and new ids every time."""
import csv
import io
import random
import secrets
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Tuple

from features.lab_feed.catalog import BY_LOINC, TESTS
from features.lab_feed.synthetic import build_oru, usual
from features.patient_record.synthetic import CHILDREN, Child
from service_hub import eligibility

ENDINGS = {"hl7": "hl7", "eligibility": "csv", "claim": "x12"}
ADULTS = (
    Child("MRN9001", "Lindqvist", "Avery", "1987-04-12", "F", 0, 0, "", ""),
    Child("MRN9002", "Adeyemi", "Jordan", "1975-11-03", "M", 0, 0, "", ""),
)
PAYERS = (("PAYER-DEMO-01", "Demo Health Plan"), ("PAYER-DEMO-02", "Example Mutual"))


def name_of(kind: str, what: str) -> str:
    return f"{kind}-{what}.{ENDINGS[kind]}"


def npi(base: str) -> str:
    """A nine digit base with its Luhn check digit (prefix 80840)."""
    total = 0
    for place, digit in enumerate(reversed("80840" + base)):
        number = int(digit) * (1 if place % 2 else 2)
        total += number - 9 if number > 9 else number
    return base + str(-total % 10)


def _token() -> str:
    return secrets.token_hex(4).upper()


def _hl7(mistakes: bool) -> str:
    now = datetime.now(timezone.utc)
    observed, sent, token = now - timedelta(minutes=30), now - timedelta(seconds=5), _token()
    messages = []
    people = [*random.sample(CHILDREN, 2), ADULTS[0]]
    for number, (person, panel) in enumerate(zip(people, ("CBC", "BMP", "CBC")), 1):
        values = {test.loinc: usual(person, test) for test in TESTS if test.panel == panel}
        messages.append(build_oru(person, panel, f"HUB{token}{number}", f"H{token}{number}", observed, values, sent))
    if mistakes:
        sodium = {"2951-2": usual(people[0], BY_LOINC["2951-2"])}
        text = build_oru(people[0], "CBC", f"HUB{token}8", f"H{token}8", observed, {"718-7": 12.5}, sent)
        unknown = build_oru(people[1], "BMP", f"HUB{token}9", f"H{token}9", observed, sodium, sent)
        messages = [messages[0], text.replace("|12.5|", "|pending|"), unknown.replace("2951-2^", "99999-9^")]
    return "\n".join(message.replace("\r", "\n") for message in messages) + "\n"


def _eligibility(mistakes: bool) -> str:
    today, token = datetime.now(timezone.utc).date(), _token()

    def row(number: int, person: Child, **changes: str) -> Dict[str, str]:
        payer_id, payer_name = PAYERS[number % 2]
        return {
            "member_id": f"DEMO-{token}-{number}", "mrn": person.mrn, "first_name": person.given, "last_name": person.family,
            "birth_date": person.birth_date, "sex": person.sex, "payer_id": payer_id, "payer_name": payer_name,
            "plan_name": "Sample PPO", "group_number": f"GRP-{100 + number % 2}",
            "coverage_start": (today - timedelta(days=90)).isoformat(), "coverage_end": "", "status": "active", **changes,
        }

    if mistakes:
        found = [
            row(1, CHILDREN[0]), row(2, CHILDREN[1], birth_date="2019-02-30"),
            row(3, CHILDREN[2], coverage_end=(today - timedelta(days=120)).isoformat()), row(4, CHILDREN[3], member_id=""),
            row(5, ADULTS[1]),
        ]
    else:
        found = [row(number, person) for number, person in enumerate((*CHILDREN, *ADULTS), 1)]
    out = io.StringIO()
    writer = csv.DictWriter(out, eligibility.COLUMNS, lineterminator="\n")
    writer.writeheader()
    writer.writerows(found)
    return out.getvalue()


Line = Tuple[str, str]  # A procedure code and its charge


def _claim(number: int, token: str, person: Child, lines: List[Line], codes: List[str], **changes: str) -> str:
    now = datetime.now(timezone.utc)
    served = (now - timedelta(days=3)).strftime("%Y%m%d")
    control, today = f"{int(token, 16) % 100_000_000 + number:09d}", now.strftime("%Y%m%d")
    payer_id, payer_name = PAYERS[(CHILDREN.index(person) + 1) % 2]  # As in the eligibility sample
    total = changes.get("total") or f"{sum(float(charge) for _, charge in lines):.2f}"
    body = [
        f"ST*837*{number:04d}*005010X222A1",
        f"BHT*0019*00*{token}{number}*{today}*{now:%H%M}*CH",
        f"NM1*85*2*CAREPATH DEMO PEDIATRICS*****XX*{changes.get('npi') or npi('199999999')}",
        f"NM1*IL*1*{person.family.upper()}*{person.given.upper()}****MI*DEMO-{token}-{number}",
        f"DMG*D8*{person.birth_date.replace('-', '')}*{person.sex}",
        f"NM1*PR*2*{payer_name}*****PI*{payer_id}",
        f"CLM*CLM-{token}-{number}*{total}***11:B:1*Y*A*Y*Y",
        f"REF*EA*{changes.get('mrn') or person.mrn}",
        "HI*" + "*".join(f"{'ABK' if i == 0 else 'ABF'}:{code.replace('.', '')}" for i, code in enumerate(codes)),
    ]
    for line, (code, charge) in enumerate(lines, 1):
        body += [f"LX*{line}", f"SV1*HC:{code}*{charge}*UN*1***1", f"DTP*472*D8*{served}"]
    body.append(f"SE*{len(body) + 1}*{number:04d}")
    head = [
        f"ISA*00*          *00*          *ZZ*CAREPATHDEMO   *ZZ*{payer_id:<15}*{now:%y%m%d}*{now:%H%M}*^*00501*{control}*0*T*:",
        f"GS*HC*CAREPATHDEMO*{payer_id}*{today}*{now:%H%M}*{int(control)}*X*005010X222A1",
    ]
    return "".join(f"{segment}~\n" for segment in [*head, *body, f"GE*1*{int(control)}", f"IEA*1*{control}"])


def _claims(mistakes: bool) -> str:
    token = _token()
    visit, cold = [("99213", "125.00"), ("87880", "22.50")], ["J02.9", "R50.9"]
    well = [("99393", "160.00"), ("90460", "28.00")]
    mateo, chidi, linh, harper = CHILDREN[:4]
    if not mistakes:
        claims = [_claim(1, token, mateo, visit, cold), _claim(2, token, linh, well, ["Z00.129"]),
                  _claim(3, token, harper, visit, cold)]
    else:
        claims = [
            _claim(1, token, mateo, visit, cold),
            _claim(2, token, chidi, well, ["Z00.129"], total="999.00"),
            _claim(3, token, linh, visit, cold, mrn="MRN1OO3"),  # Letters for zeros: only dbt can tell that nobody has it
            _claim(4, token, harper, well, ["Z00.129"], npi="1234567890"),
        ]
    return "".join(claims)


def sample(kind: str, what: str) -> Tuple[str, str]:
    """The name and text of a new sample file."""
    make = {"hl7": _hl7, "eligibility": _eligibility, "claim": _claims}[kind]
    return name_of(kind, what), make(what == "mistakes")


def joined(kind: str, raws: List[str]) -> str:
    """The records of a file as one file again, for sending it once more."""
    if kind == "eligibility":
        header = raws[0].split("\n", 1)[0]
        return "\n".join([header, *(raw.split("\n", 1)[1] for raw in raws)]) + "\n"
    return "\n".join(raws) + "\n"
