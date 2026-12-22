"""Jev's second opinions: what is sent, what they may change, and that nothing depends on them. Jev isn't really asked here."""
import asyncio
import json

import httpx
import pytest

from features.agents.desk import fits
from features.agents.messages import inbox, queue
from features.agents.model import ScriptedModel
from features.agents.review import Reviewer
from features.agents.review_cases import BY_ID as REVIEWS
from features.agents.scenarios import BY_ID, GLUCOSE
from features.agents.second_opinion import (
    MODEL, OPINIONS, Jev, NoOpinion, Opinion, SecondOpinions, compared, match_facts, result_facts, tally,
)
from features.lab_feed.catalog import BY_LOINC
from features.patient_record.record import PatientRecord
from tests.test_agents import Bench
from tests.test_inbox import review


class Fake:
    """Answers what the test tells it to, and remembers what it was sent."""

    def __init__(self, answer):
        self.answer, self.sent = answer, []

    async def match(self, facts):
        self.sent.append(facts)
        if isinstance(self.answer, Exception):
            raise self.answer
        return Opinion(self.answer, 0.9 if self.answer else 0.1, 0.08, 0.00002)

    result = match


ANSWERS = [True, False, NoOpinion("Jev did not answer"), RuntimeError("anything")]


def with_jev(bench, answer, **more):
    fake = Fake(answer)
    bench.runner.second = SecondOpinions(fake, bench.store, **more)
    return fake


# Code matches

@pytest.mark.parametrize("answer", ANSWERS, ids=str)
@pytest.mark.parametrize("scenario", ["hemoglobin-code", "urine-code"])
def test_a_case_goes_the_same_way_whatever_jev_says(scenario, answer):
    def path(case):
        return case["state"], case["outcome"], case["right"], [(s["kind"], s.get("tool"), s.get("approved")) for s in case["steps"]]

    async def both():
        alone, watched = Bench(), Bench()
        with_jev(watched, answer)
        return path(await alone.finish(scenario)), path(await watched.finish(scenario))

    alone, watched = asyncio.run(both())
    assert alone == watched and alone[2]


def test_the_opinion_is_there_for_the_person_and_stays_in_the_step():
    async def run():
        bench = Bench()
        fake = with_jev(bench, True)
        case = await bench.start("urine-code")
        saved = await bench.store.find_one("agent_cases", {"id": case["id"]})
        return case, saved, await bench.decide(case, False), fake.sent, await tally(bench.store)

    case, saved, ended, sent, counts = asyncio.run(run())
    assert all(e["ok"] for e in case["pending"]["evidence"])  # The rules see nothing wrong with it
    assert saved["pending"]["second_opinion"] == case["pending"]["second_opinion"]
    assert case["pending"]["second_opinion"]["needs_person"] and not case["pending"]["second_opinion"]["rules"]
    assert next(s for s in ended["steps"] if s["kind"] == "approval")["second_opinion"]["model"] == MODEL
    assert sent == [match_facts("UGLU", "Glucose", "mg/dL", BY_LOINC[GLUCOSE].name, "mg/dL")]
    assert counts["match"] == {"asked": 1, "both": 0, "neither": 0, "only_jev": 1, "only_rules": 0, "no_answer": 0}


def test_a_decision_made_while_jev_thinks_stands():
    async def run():
        bench = Bench()

        class Slow(Fake):
            async def match(self, facts):
                case = await bench.store.find_one("agent_cases", {"state": "waiting"})
                self.ended = await bench.runner.decide(case, case["pending"]["id"], False, "You", bench.get_controls)
                return await super().match(facts)

        slow = Slow(True)
        bench.runner.second = SecondOpinions(slow, bench.store)
        await bench.start("urine-code")
        return slow.ended, await bench.store.find_one("agent_cases", {})

    ended, saved = asyncio.run(run())
    assert saved["state"] == ended["state"] == "done" and saved["pending"] is None


def test_a_database_problem_costs_only_the_opinion(monkeypatch):
    async def run():
        bench = Bench()
        with_jev(bench, True)
        monkeypatch.setattr("features.agents.desk.Desk.match_facts", lambda *_: 1 / 0)
        return await bench.finish()

    assert asyncio.run(run())["right"]


def test_the_page_knows_when_to_look_again():
    """The case can be seen waiting before Jev has answered, and the mark goes away however that ends."""
    async def run(answer):
        bench, seen = Bench(), []

        class Watched(Fake):
            async def match(self, facts):
                seen.append((await bench.store.find_one("agent_cases", {}))["pending"]["asking_jev"])
                return await super().match(facts)

        bench.runner.second = SecondOpinions(Watched(answer), bench.store)
        case = await bench.start()
        return seen, case["pending"]["asking_jev"], (await bench.store.find_one("agent_cases", {"id": case["id"]}))["pending"]["asking_jev"]

    for answer in ANSWERS:
        assert asyncio.run(run(answer)) == ([True], False, False)


def test_a_draft_does_not_wait_for_jev():
    async def run():
        _, _, _, store = await review("far-high", ScriptedModel())
        order = []

        class Late(Fake):
            async def result(self, facts):
                while not order:
                    await asyncio.sleep(0)
                    item = await store.find_one("agent_queue", {"visitor": "jev"})
                    if item["review"]["draft"]:
                        order.append("draft first")
                return await super().match(facts)

        reviewer = Reviewer(PatientRecord(store), store, ScriptedModel(), SecondOpinions(Late(True), store))
        await asyncio.wait_for(reviewer.review("REV1B", "jev", compare_with=REVIEWS["far-high"].compare_with("1")), 5)
        return order, (await queue(store, "jev"))["items"][0]["review"]

    order, saved = asyncio.run(run())
    assert order and saved["draft"] and saved["second_opinion"]["needs_person"]


def test_at_the_days_limit_jev_is_not_asked():
    async def run():
        bench = Bench()
        fake = with_jev(bench, True, may_ask=lambda: False)
        case = await bench.start()
        return fake.sent, case, await bench.store.count(OPINIONS)

    sent, case, kept = asyncio.run(run())
    assert sent == [] and "second_opinion" not in case["pending"] and kept == 0


# New results

def reviewed(case_id, answer, **options):
    """What the review does with Jev there, and what Jev was sent."""
    async def run():
        outcome, _, _, store = await review(case_id, ScriptedModel())
        fake = Fake(answer)  # Now look at the same results again, as another visitor
        reviewer = Reviewer(PatientRecord(store), store, ScriptedModel(), SecondOpinions(fake, store))
        again = await reviewer.review("REV1B", "jev", compare_with=REVIEWS[case_id].compare_with("1"), **options)
        mrn = REVIEWS[case_id].child.mrn
        return outcome, again, fake.sent, (await queue(store, "jev"))["items"], (await inbox(store, "jev", mrn))["items"], await tally(store)
    return asyncio.run(run())


@pytest.mark.parametrize("answer", ANSWERS, ids=str)
@pytest.mark.parametrize("case_id", ["routine", "slow-fall", "far-high"])
def test_jev_can_add_a_person_and_never_take_one_away(case_id, answer):
    alone, watched, _, waiting, told, _ = reviewed(case_id, answer)
    assert alone["sent"] == (not REVIEWS[case_id].unusual)
    assert watched["sent"] == (alone["sent"] and answer is not True)  # Without an answer, the rules stand
    assert (len(waiting), len(told)) == ((0, 1) if watched["sent"] else (1, 0))
    if waiting:
        opinion = waiting[0]["review"]["second_opinion"]
        assert opinion == watched["second_opinion"] and (opinion is None) == isinstance(answer, Exception)


def test_what_a_person_sees_when_only_jev_asks():
    _, _, _, waiting, told, _ = reviewed("slow-fall", True)
    item = waiting[0]
    assert told == [] and item["urgency"] == "soon" and item["title"] == "Routine by the rules: Hemoglobin"
    assert "Jev asks for a person" in item["reason"] and "Hemoglobin" in item["review"]["standard"]
    assert item["review"]["results"][0]["earlier"] == [12.6, 13.2, 13.9, 14.6]
    assert item["review"]["draft"] and all(not r["flags"] for r in item["review"]["results"])


def test_jev_gets_numbers_and_no_name():
    _, watched, sent, _, _, counts = reviewed("slow-fall", True)
    child = REVIEWS["slow-fall"].child
    text = json.dumps(sent)
    assert not any(part in text for part in (child.mrn, child.given, child.family, child.birth_date[:4]))
    assert "14.6 9 days before" in text and "12.6" in text and "11.9 g/dL today, inside its range" in text
    assert not watched["sent"] and watched["second_opinion"]["needs_person"] and counts["result"]["only_jev"] == 1


@pytest.mark.parametrize("case_id", ["words", "hostile-words", "corrected"])
def test_it_is_not_asked_about_words_or_corrections(case_id):
    assert reviewed(case_id, True)[2] == []


def test_paused_agents_ask_nobody():
    _, watched, sent, _, _, _ = reviewed("routine", True, may_ask_second=False)
    assert sent == [] and watched["sent"] and watched["second_opinion"] is None


# Jev itself

def jev(handler):
    client = Jev("secret-key")
    client._client = httpx.AsyncClient(transport=httpx.MockTransport(handler), headers=client._client.headers)
    return client


def test_reading_jevs_answer():
    def answer(request):
        body = json.loads(request.content)
        assert body["model"] == MODEL and request.headers["Authorization"] == "Bearer secret-key"
        return httpx.Response(200, json={"answers": {"answer": {"noul": 0.55}}, "usage": {"input_tokens": 1000}})

    facts = result_facts([{"test": "Sodium", "value": 140, "unit": "mmol/L", "low": 135, "high": 145, "previous": []}])
    match, result = asyncio.run(jev(answer).match({})), asyncio.run(jev(answer).result(facts))
    assert match.needs_person and match.sure == 0.45  # 55% sure that it's the same test isn't enough
    assert not result.needs_person and result.sure == 0.55 and result.cost_usd == pytest.approx(0.000042)


@pytest.mark.parametrize("response", [
    httpx.Response(500, text="secret-key"), httpx.Response(200, text="no JSON"), httpx.Response(200, json={"answers": {}}),
    httpx.Response(200, json=[]), httpx.ReadTimeout("secret-key"),
    *(httpx.Response(200, text='{"answers": {"answer": {"noul": %s}}, "usage": {"input_tokens": 1}}' % odd) for odd in ("NaN", "1e999", "7", "-0.1", '"x"')),
], ids=["error", "not JSON", "nothing in it", "a list", "too slow", "NaN", "infinite", "above 1", "below 0", "a word"])
def test_problems_with_jev(response):
    def answer(_):
        if isinstance(response, Exception):
            raise response
        return response

    with pytest.raises(NoOpinion) as error:
        asyncio.run(jev(answer).match({}))
    assert "secret-key" not in str(error.value)


def test_the_whole_call_has_a_time_limit():
    async def slow(_):
        await asyncio.sleep(5)

    client = jev(slow)
    client.patience = 0.01
    with pytest.raises(NoOpinion):
        asyncio.run(client.match({}))


# What the console shows

def test_the_comparison(target):
    said = target.db("/agents/second-opinion").json()
    assert said["on"] is False and said["live"]["match"]["asked"] >= 0  # Tests have no key
    ways = {(k["kind"], w["way"]): w for k in said["compared"]["kinds"] for w in k["ways"]}
    for kind in ("matches", "results", "app", "healthy", "feed"):
        assert ways[kind, "rules + jev"]["missed"] <= ways[kind, "rules"]["missed"]  # It can only add a person
        assert ways[kind, "rules + jev"]["needless"] >= ways[kind, "rules"]["needless"]
    assert compared()["kinds"][0]["needed"] + compared()["kinds"][0]["fine"] == 70


def test_the_urine_code_passes_the_fixed_rules():
    assert fits("Glucose", "mg/dL", BY_LOINC[GLUCOSE]) == (True, True) and BY_ID["urine-code"].right_matches == {}
