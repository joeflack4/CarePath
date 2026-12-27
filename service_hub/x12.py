"""
A small reader of the 837P-like claims the hub takes: one claim transaction in its envelope.

The delimiters come from the ISA segment. It reads a part of the format, not all of it: other segments are left alone.
"""
import re
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Dict, List, NamedTuple, Optional, Tuple

Segment = List[str]


class X12Error(ValueError):
    """Raised when text isn't an X12 interchange."""


class Interchange(NamedTuple):
    element: str
    component: str
    terminator: str
    segments: List[Segment]

    def text(self, segments: List[Segment]) -> str:
        end = self.terminator if self.terminator in "\r\n" else self.terminator + "\n"
        return "".join(self.element.join(segment) + end for segment in segments).rstrip("\n")


def read(raw: str) -> Interchange:
    """The segments of a text that starts with ISA."""
    text = raw.lstrip("\ufeff").strip()
    if not text.startswith("ISA") or len(text) < 20:
        raise X12Error("The text does not start with an ISA segment")
    element = text[3]
    parts = text.split(element, 16)
    if len(parts) != 17 or len(parts[16]) < 2:
        raise X12Error("The ISA segment needs 16 elements and a segment terminator")
    component, terminator = parts[16][0], parts[16][1]
    marks = (element, component, terminator)
    if len(set(marks)) != 3 or any(mark.isalnum() or mark == " " for mark in marks):
        raise X12Error("The ISA segment's delimiters must be three different punctuation marks")
    segments = [line.strip("\r\n ").split(element) for line in text.split(terminator) if line.strip()]
    return Interchange(element, component, terminator, segments)


def npi_is_valid(npi: str) -> bool:
    """Ten digits with a Luhn check digit, counted with the card issuer prefix 80840."""
    if not re.fullmatch(r"[0-9]{10}", npi):
        return False
    total = 0
    for place, digit in enumerate(reversed("80840" + npi)):
        number = int(digit) * (2 if place % 2 else 1)
        total += number - 9 if number > 9 else number
    return total % 10 == 0


def _short(text: str) -> str:
    return text[:40] or "(none)"


def _at(segment: Optional[Segment], number: int) -> str:
    return segment[number].strip() if segment and number < len(segment) else ""


def _day(text: str) -> Optional[date]:
    if not re.fullmatch(r"[0-9]{8}", text):
        return None
    try:
        return datetime.strptime(text, "%Y%m%d").date()
    except ValueError:
        return None


def _amount(text: str) -> Optional[Decimal]:
    return Decimal(text) if re.fullmatch(r"[0-9]{1,9}(\.[0-9]{1,2})?", text) else None


class _Claim:
    """Reads one transaction, and collects everything that's wrong with it."""

    def __init__(self, interchange: Interchange, today: date):
        self.x, self.today = interchange, today
        self.segments = interchange.segments
        self.reasons: List[Dict[str, str]] = []

    def wrong(self, where: str, text: str) -> None:
        self.reasons.append({"where": where, "text": text})

    def first(self, name: str, qualifier: str = "") -> Optional[Segment]:
        return next((s for s in self.segments if s[0] == name and (not qualifier or _at(s, 1) == qualifier)), None)

    def shaped(self, where: str, value: str, pattern: str, what: str) -> str:
        if not value:
            self.wrong(where, f"{what} is missing")
        elif not re.fullmatch(pattern, value):
            self.wrong(where, f'{what} "{_short(value)}" doesn\'t have the right form')
        return value

    def envelope(self) -> bool:
        names = [segment[0] for segment in self.segments]
        whole = True
        for name in ("ISA", "GS", "ST", "SE", "GE", "IEA"):
            if names.count(name) != 1:
                self.wrong(name, f"There must be one {name} segment, but there are {names.count(name)}")
                whole = False
        if not whole:
            return False
        places = [names.index(name) for name in ("ISA", "GS", "ST", "SE", "GE", "IEA")]
        if places != sorted(places) or places[0] != 0 or places[-1] != len(names) - 1:
            self.wrong("ISA", "The envelope segments are not in order: ISA GS ST ... SE GE IEA")
            return False
        isa, gs, st, se, ge, iea = (self.segments[place] for place in places)
        if _at(st, 1) != "837":
            self.wrong("ST01", f"Only 837 claims are taken, not {_short(_at(st, 1))}")
        for where, got, expected, what in (
            ("SE01", _at(se, 1), places[3] - places[2] + 1, "segments"),
            ("GE01", _at(ge, 1), 1, "transaction"),
            ("IEA01", _at(iea, 1), 1, "group"),
        ):
            if not re.fullmatch(r"[0-9]{1,10}", got) or int(got) != expected:
                self.wrong(where, f"The count says {_short(got)} {what}, but there {'are' if expected != 1 else 'is'} {expected}")
        for where, got, expected, other in (
            ("SE02", _at(se, 2), _at(st, 2), "ST02"), ("GE02", _at(ge, 2), _at(gs, 6), "GS06"), ("IEA02", _at(iea, 2), _at(isa, 13), "ISA13"),
        ):
            if not got or got != expected:
                self.wrong(where, f"control number {_short(got)} doesn't match {other}, {_short(expected)}")
        return True

    def lines(self, diagnoses: int) -> List[Dict[str, Any]]:
        found: List[Dict[str, Any]] = []
        groups: List[List[Segment]] = []
        for segment in self.segments:
            if segment[0] == "LX":
                groups.append([segment])
            elif segment[0] == "SE":
                break
            elif groups:
                groups[-1].append(segment)
        if not groups:
            self.wrong("LX", "The claim has no service lines")
        for number, group in enumerate(groups[:100], 1):
            line, label = group[0], f" (line {number})"
            sequence = _at(line, 1)
            if not re.fullmatch(r"[1-9][0-9]{0,2}", sequence) or any(str(f["sequence"]) == sequence for f in found):
                self.wrong("LX01" + label, f"Line number {_short(sequence)} must be a number that no other line has")
                sequence = str(1000 + number)
            service = next((s for s in group if s[0] == "SV1"), None)
            when = next((s for s in group if s[0] == "DTP" and _at(s, 1) == "472"), None)
            if not service:
                self.wrong("SV1" + label, "The line has no SV1 segment")
            procedure = _at(service, 1).split(self.x.component)
            code = procedure[1] if len(procedure) > 1 else ""
            if service:
                if procedure[0] != "HC":
                    self.wrong("SV101" + label, f"Procedure codes must be HC, not {_short(procedure[0])}")
                self.shaped("SV101" + label, code, r"[0-9]{4}[0-9A-Z]|[A-V][0-9]{4}", "The procedure code")
            amount = _amount(_at(service, 2))
            if service and amount is None:
                self.wrong("SV102" + label, f'The charge "{_short(_at(service, 2))}" is not an amount')
            quantity = _amount(_at(service, 4))
            if service and (quantity is None or quantity <= 0):
                self.wrong("SV104" + label, f'The quantity "{_short(_at(service, 4))}" must be above 0')
            pointers = _at(service, 7).split(self.x.component) if _at(service, 7) else []
            if any(not re.fullmatch(r"[1-9][0-9]?", p) or int(p) > diagnoses for p in pointers):
                self.wrong("SV107" + label, "The diagnosis pointer names a diagnosis that isn't in HI")
                pointers = []
            days = _at(when, 3).split("-")
            start, end = _day(days[0]), _day(days[-1])
            expected = {"D8": 1, "RD8": 2}.get(_at(when, 2))
            if not when:
                self.wrong("DTP*472" + label, "The line has no date of service")
            elif len(days) != expected or not start or not end or end < start or start.year < 1900:
                self.wrong("DTP03" + label, f'"{_short(_at(when, 3))}" is not a date of service')
                start = end = None
            found.append({
                "sequence": int(sequence), "code": code, "amount": None if amount is None else float(amount),
                "quantity": None if quantity is None else float(quantity), "diagnoses": [int(p) for p in pointers[:12]],
                "date": start.isoformat() if start else None, "end": end.isoformat() if end else None,
            })
        if len(groups) > 100:
            self.wrong("LX", "A claim can have at most 100 lines")
        return found

    def read(self) -> Dict[str, Any]:
        self.envelope()
        provider = self.first("NM1", "85")
        subscriber = self.first("NM1", "IL")
        payer = self.first("NM1", "PR")
        born_segment = self.first("DMG")
        claim = self.first("CLM")
        reference = self.first("REF", "EA")
        for segment, name, what in (
            (provider, "NM1*85", "the billing provider"), (subscriber, "NM1*IL", "the subscriber"), (payer, "NM1*PR", "the payer"),
            (born_segment, "DMG", "the birth date and sex"), (claim, "CLM", "the claim"), (reference, "REF*EA", "the medical record number"),
        ):
            if not segment:
                self.wrong(name, f"The segment with {what} is missing")
        if sum(segment[0] == "CLM" for segment in self.segments) > 1:
            self.wrong("CLM", "A transaction can have only one claim")

        npi = _at(provider, 9)
        if provider:
            if _at(provider, 8) != "XX":
                self.wrong("NM1*85 NM108", "The provider must be named by an NPI (XX)")
            if not npi_is_valid(npi):
                self.wrong("NM1*85 NM109", f'"{_short(npi)}" is not a valid NPI')
        member, family, given = _at(subscriber, 9), _at(subscriber, 3)[:80], _at(subscriber, 4)[:80]
        if subscriber:
            self.shaped("NM1*IL NM109", member, r"[A-Za-z0-9-]{1,50}", "The member id")
            if not family:
                self.wrong("NM1*IL NM103", "The subscriber's family name is missing")
        payer_id, payer_name = _at(payer, 9), _at(payer, 3)[:120]
        if payer:
            self.shaped("NM1*PR NM109", payer_id, r"[A-Za-z0-9-]{1,50}", "The payer id")
        born, sex = _day(_at(born_segment, 2)), _at(born_segment, 3)
        if born_segment:
            if _at(born_segment, 1) != "D8" or not born or born > self.today or born.year < 1900:
                self.wrong("DMG02", f'"{_short(_at(born_segment, 2))}" is not a birth date')
                born = None
            if sex not in ("M", "F", "U"):
                self.wrong("DMG03", f"Sex must be M, F or U, not {_short(sex)}")

        number, total, frequency = _at(claim, 1), _amount(_at(claim, 2)), ""
        mrn = _at(reference, 2)
        if reference:
            self.shaped("REF02", mrn, r"[A-Za-z0-9.-]{1,50}", "The medical record number")
        if claim:
            self.shaped("CLM01", number, r"[A-Za-z0-9._-]{1,38}", "The claim number")
            if total is None or total <= 0:
                self.wrong("CLM02", f'The total "{_short(_at(claim, 2))}" must be an amount above 0')
            place = _at(claim, 5).split(self.x.component)
            frequency = place[2] if len(place) == 3 else ""
            if frequency not in ("1", "7", "8"):
                self.wrong("CLM05-3", f"The frequency must be 1 (new), 7 (replacement) or 8 (void), not {_short(frequency)}")

        diagnoses: List[str] = []
        codes = next((s for s in self.segments if s[0] == "HI"), None)
        if not codes:
            self.wrong("HI", "The claim has no diagnosis codes")
        for place, composite in enumerate((codes or [""])[1:13], 1):
            qualifier, _, code = composite.partition(self.x.component)
            if qualifier != ("ABK" if place == 1 else "ABF"):
                self.wrong(f"HI{place:02}-1", "The first diagnosis is ABK and the others are ABF")
            if not re.fullmatch(r"[A-Z][0-9][0-9A-Z](\.?[0-9A-Z]{1,4})?", code):
                self.wrong(f"HI{place:02}-2", f'"{_short(code)}" is not an ICD-10 code')
            diagnoses.append(code if "." in code or len(code) <= 3 else f"{code[:3]}.{code[3:]}")

        lines = self.lines(len(diagnoses))
        charges = [line["amount"] for line in lines]
        if total is not None and charges and None not in charges:
            added = sum((Decimal(str(charge)) for charge in charges), Decimal(0))
            if added != total:
                self.wrong("CLM02", f"The claim's total is {total:.2f}, but its lines add up to {added:.2f}")

        header = self.first("BHT")
        created = _day(_at(header, 4))
        return {
            "claim_number": number, "total": None if total is None else float(total), "frequency": frequency, "mrn": mrn,
            "created": created.isoformat() if created else None, "member_id": member,
            "patient": {"family": family, "given": given, "birth_date": born.isoformat() if born else None, "sex": sex},
            "payer": {"id": payer_id, "name": payer_name}, "provider": {"npi": npi, "name": _at(provider, 3)[:120]},
            "diagnoses": diagnoses, "lines": lines,
        }


def read_claim(raw: str, today: Optional[date] = None) -> Tuple[Dict[str, Any], List[Dict[str, str]]]:
    """What the claim says, and everything that's wrong with it."""
    try:
        interchange = read(raw)
    except X12Error as error:
        return {}, [{"where": "ISA", "text": str(error)}]
    claim = _Claim(interchange, today or date.today())
    return claim.read(), claim.reasons
