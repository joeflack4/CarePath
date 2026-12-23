"""
Who a patient has seen, and what is booked. All synthetic.

The doctors are in data/synthetic/providers.jsonl, and each visit names one. Appointments are worked out when somebody reads the
record, because a stored date would soon be in the past: each one comes round again after a fixed number of weeks, always on the same
weekday. So a date stays the same until its day comes, and then the next one shows.
"""
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, NamedTuple, Optional

from service_db_api.db.base import DataStore, Record


class Slot(NamedTuple):
    first: date  # Any past day on which it could have been
    weeks: int  # Until it comes round again
    time: str  # As the clinic's clock shows it
    reason: str
    provider: str


SLOTS: Dict[str, List[Slot]] = {
    "MRN1001": [Slot(date(2026, 1, 13), 9, "15:30", "Well-child visit", "PROV-1002")],
    "MRN1002": [Slot(date(2026, 1, 7), 7, "09:00", "Follow-up on lab results", "PROV-1003"),
                Slot(date(2026, 2, 19), 26, "14:15", "Eye exam", "PROV-1004")],
    "MRN1003": [Slot(date(2026, 1, 22), 8, "10:45", "Well-child visit", "PROV-1002")],
    "MRN1004": [Slot(date(2026, 1, 5), 6, "08:30", "Follow-up on lab results", "PROV-1002"),
                Slot(date(2026, 3, 11), 20, "16:00", "Well-child visit", "PROV-1003")],
    # MRN1005 has nothing booked, so that this can be tried too
    "P000123": [Slot(date(2026, 1, 20), 11, "11:00", "Diabetes follow-up", "PROV-1001"),
                Slot(date(2026, 2, 5), 30, "13:20", "Eye exam", "PROV-1004")],
}


def today() -> date:
    return datetime.now(timezone.utc).date()


def next_day(slot: Slot, now: date) -> date:
    """The first day after `now` that this slot falls on."""
    cycle = timedelta(weeks=slot.weeks)
    return slot.first + cycle * max(0, (now - slot.first) // cycle + 1)


def describe(provider: Record) -> Dict[str, str]:
    name = provider["name"]
    return {"doctor": f"Dr. {name['first']} {name['last']}", "specialty": provider["specialty"], "place": provider["location"]}


async def providers(store: DataStore) -> Dict[str, Record]:
    return {provider["provider_id"]: provider for provider in await store.find("providers")}


def appointments(mrn: str, doctors: Dict[str, Record], now: Optional[date] = None) -> List[Dict[str, Any]]:
    """What is booked, soonest first. `at` is the clinic's own time, without a time zone."""
    now = now or today()
    found = [{"at": f"{next_day(slot, now)}T{slot.time}", "reason": slot.reason, **describe(doctors[slot.provider])}
             for slot in SLOTS.get(mrn, []) if slot.provider in doctors]
    return sorted(found, key=lambda appointment: appointment["at"])


def doctor_of(visit: Record, doctors: Dict[str, Record]) -> Optional[str]:
    provider = doctors.get(visit.get("provider_id"))
    return describe(provider)["doctor"] if provider else None


def visit_kind(visit: Record) -> str:
    """One of our own names, never the words of the note."""
    return "Well-child visit" if "Well-child" in (visit.get("notes") or "") else "Clinic visit"


def visit_kinds(visits: List[Record]) -> List[Dict[str, str]]:
    """The day and kind of every visit, newest first."""
    return [{"date": visit["start"][:10], "kind": visit_kind(visit)} for visit in sorted(visits, key=lambda v: v["start"], reverse=True)]


def doctors_seen(visits: List[Record], doctors: Dict[str, Record]) -> List[Dict[str, Any]]:
    """Each doctor with the days of the visits, newest first."""
    seen: Dict[str, List[str]] = {}
    for visit in sorted(visits, key=lambda v: v["start"], reverse=True):
        if visit.get("provider_id") in doctors:
            seen.setdefault(visit["provider_id"], []).append(visit["start"][:10])
    return [{**describe(doctors[id]), "visits": days} for id, days in seen.items()]
