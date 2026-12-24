"""The harder cases are possible: the lab feed does with each of them what the case needs. No agent runs here."""
import asyncio
from datetime import datetime, timezone

import pytest

from evals.harder_cases import ALREADY_THERE, CASES, FIXED, HANDED_OVER
from features.lab_feed.ingest import Ingest
from features.patient_record.record import CAREPATH, PatientRecord
from features.patient_record.resources import patient
from features.patient_record.synthetic import CHILDREN
from service_db_api.config import settings as db_settings
from service_db_api.db.memory import MemoryStore


@pytest.mark.parametrize("case", CASES, ids=lambda case: case.id)
def test_the_feed_does_what_the_case_needs(case):
    async def go():
        record = PatientRecord(MemoryStore(db_settings.SYNTHETIC_DATA_DIR))
        for child in (*CHILDREN, *case.patients):
            await record.add_patient(patient(child.mrn, child.family, child.given, child.birth_date, child.sex), CAREPATH)
        texts = case.texts("F1", "LAB1", datetime.now(timezone.utc))
        outcomes = [await Ingest(record).process(text) for text in texts]

        async def stored():
            return {r["resource"]["code"]["coding"][0]["code"]: r["resource"].get("valueQuantity", {}).get("value")
                    for r in await record.order("F1") if r["mrn"] == case.child.mrn}

        before = await stored()
        if case.ends == ALREADY_THERE:
            assert before == case.holds, outcomes
        elif case.ends == FIXED:
            assert before != case.holds, "There's nothing to fix"
            for number in case.replay:
                assert outcomes[number].status == "error", "Only a rejected message can go through again"
                again = await Ingest(record, matches={**case.matched, **case.codes}).process(texts[number])
                assert again.status == "processed", again.error
            assert await stored() == case.holds
        else:
            assert case.ends == HANDED_OVER and not case.codes and not case.holds

    asyncio.run(go())


def test_the_set_is_mixed():
    assert len({case.id for case in CASES}) == len(CASES)
    assert all(case.why for case in CASES)
    aside = [case for case in CASES if case.aside]
    assert len(CASES) / 4 <= len(aside) <= len(CASES) / 2
    assert {case.ends for case in aside} == {FIXED, ALREADY_THERE, HANDED_OVER}
