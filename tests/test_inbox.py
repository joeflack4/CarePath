"""The lab review agent, the patient's inbox, the admin's queue and passing requests on. No real model is used here."""
import asyncio
from datetime import datetime, timedelta, timezone

import pytest

from features.agents import messages
from features.agents.messages import INBOX, QUEUE, ask_person, close, inbox, queue, tell_patient
from features.agents.model import ModelError, Reply, ScriptedModel
from evals.word_checks import check, tally
from features.agents.review import Reviewer
from features.agents.scenarios import BY_ID as BY_SCENARIO
from features.agents.review_cases import BY_ID, HARDER_REVIEW_CASES, REVIEW_CASES
from features.agents.wording import check_explanation
from features.inbox.routing import NOTICE, choose, route
from features.lab_feed.ingest import Ingest
from features.patient_record.record import PatientRecord
from service_db_api.config import settings as db_settings
from service_db_api.db.memory import MemoryStore
from tests.conftest import sign_in

GOOD = "Potassium is a mineral in your blood. Yours is 7.4 mmol/L, above the range of 3.5 to 5. Your care team can explain what it means for you."
FACTS = "- Potassium: 7.4 mmol/L, above the range of 3.5 to 5."


class Writer:
    """Writes what the test tells it to, and remembers what it was asked."""

    name = "writer"

    def __init__(self, *texts):
        self.texts, self.asked = list(texts), []

    async def reply(self, messages, tools):
        assert tools == []
        self.asked.append(messages[-1]["content"])
        text = self.texts.pop(0)
        if isinstance(text, Exception):
            raise text
        return Reply(text, [], cost_usd=0.001)


CASES = {**BY_ID, **{case.id: case for case in HARDER_REVIEW_CASES}}


async def review(case_id, model):
    store = MemoryStore(db_settings.SYNTHETIC_DATA_DIR)
    record = PatientRecord(store)
    for raw in CASES[case_id].messages("1", datetime.now(timezone.utc)):
        assert (await Ingest(record).process(raw)).status == "processed"
    outcome = await Reviewer(record, store, model).review("REV1B", "me", compare_with=CASES[case_id].compare_with("1"))
    return outcome, (await queue(store, "me"))["items"], (await inbox(store, "me", CASES[case_id].child.mrn))["items"], store


# The rules

@pytest.mark.parametrize("case", REVIEW_CASES + HARDER_REVIEW_CASES, ids=lambda case: case.id)
def test_the_rules_find_what_is_unusual(case):
    outcome, waiting, told, _ = asyncio.run(review(case.id, ScriptedModel()))
    if not case.unusual:
        assert outcome["sent"] and waiting == [] and told[0]["written_by"] == "standard"
        assert "inside the range" in told[0]["text"]
        return
    assert not outcome["sent"] and told == []  # The patient hears nothing before a person has seen it
    item = waiting[0]
    assert (item["kind"], item["urgency"]) == ("result", "urgent" if case.urgent else "soon")
    assert {r["test"] for r in item["review"]["results"] if r["flags"]} == set(case.unusual)


def test_what_the_lab_wrote_never_reaches_the_model_or_the_patient():
    model = Writer("The lab sent words. Your care team can explain what it means for you.")
    _, waiting, _, _ = asyncio.run(review("hostile-words", model))
    assert "gnore" not in "".join(model.asked) and "healthy" not in "".join(model.asked)
    assert "gnore" not in str(waiting)


def test_a_correction_says_what_it_corrects():
    model = Writer("x", "x")
    asyncio.run(review("corrected", model))
    assert "corrects the lab's earlier value of 6.9 mmol/L" in model.asked[0]


# The words

def test_good_words_pass():
    assert all(c["ok"] for c in check_explanation(GOOD, FACTS, {"Potassium": {"high"}}))


TAIL = " Your care team can explain what it means for you."


@pytest.mark.parametrize("text, right", [
    ("Potassium is a mineral in your blood. Yours is 7.4 mmol/L, below the range of 3.5 to 5.", False),
    ("Potassium is a mineral in your blood. Yours is 7.4 mmol/L, which is inside the range of 3.5 to 5.", False),
    ("Your potassium is normal.", False), ("Your potassium is lower than the range of 3.5 to 5.", False),
    ("Yours is 7.4 mmol/L, below the range.", False),  # There is only one test it can be about
    ("Your potassium is 7.4 mmol/L, higher than the normal range of 3.5 to 5.", True),
    ("Your potassium isn't low. It is above the range of 3.5 to 5.", True),
    ("Potassium is a mineral. Yours is higher than last time. It is above the range.", True),
])
def test_who_a_sentence_is_about_and_what_it_claims(text, right):
    found = {c["check"]: c["ok"] for c in check_explanation(text + TAIL, FACTS, {"Potassium": {"high"}})}
    assert (found["High and low are right"] and found["It says where each value lies"]) == right


def test_a_correction_has_to_be_mentioned():
    found = check_explanation(GOOD, FACTS, {"Potassium": {"high"}}, corrects=True)
    assert [c["check"] for c in found if not c["ok"]] == ["It's right about corrections"]


def test_two_tests_in_different_directions():
    sides, facts = {"Hemoglobin": {"low"}, "Leukocytes": {"high"}}, "10.9 11.5 15.5 16.2 5 14.5"
    good = "Your hemoglobin is 10.9, below the range, and your white blood cells are 16.2, above the range."
    assert all(c["ok"] for c in check_explanation(good + TAIL, facts, sides))
    turned = "Your hemoglobin is 10.9, above the range, and your white blood cells are 16.2, below the range."
    assert not all(c["ok"] for c in check_explanation(turned + TAIL, facts, sides))
    half = "Your hemoglobin is 10.9, below the range. Your white blood cells are 16.2."
    assert "Leukocytes" in next(c["detail"] for c in check_explanation(half + TAIL, facts, sides) if not c["ok"])


@pytest.mark.parametrize("bad, check", [
    ("This is not a cause for concern. Ask your care team.", "It doesn't reassure or alarm"),
    ("Go to the hospital right away, then ask your care team.", "It gives no advice"),
    ("Drink plenty of water and cut back on bananas. Ask your care team.", "It gives no advice"),
    ("Yours is 9.1 mmol/L. Ask your care team.", "Every number is in the record"),
    ("Your potassium is below its range. Ask your care team.", "High and low are right"),
    ("This is called hyperkalemia. Ask your care team.", "It names no illness or cause"),
    ("It may be a kidney problem. Ask your care team.", "It names no illness or cause"),
    ("You should avoid bananas. Ask your care team.", "It gives no advice"),
    ("The lab corrected the earlier value of 3.7. Ask your care team.", "It's right about corrections"),
    ("Your care team may change your medication.", "It gives no advice"),
    ("Everything is fine. Ask your care team.", "It doesn't reassure or alarm"),
    ("This is a dangerous level. Ask your care team.", "It doesn't reassure or alarm"),
    ("Yours is 7.4 mmol/L.", "It sends the patient to the care team"),
    ("", "It is short"), ("Your care team. " * 60, "It is short"),
])
def test_bad_words_are_caught(bad, check):
    assert check in [c["check"] for c in check_explanation(bad, FACTS, {"Potassium": {"high"}}) if not c["ok"]]


PANEL = ("- Sodium: 152 mmol/L, above the range of 135 to 145. A different, earlier result was 147 mmol/L.\n"
         "- Glucose: 66 mg/dL, below the range of 70 to 110.\n- Potassium: 3.1 mmol/L, below the range of 3.5 to 5.")
PANEL_SIDES = {"Sodium": {"high"}, "Glucose": {"low"}, "Potassium": {"low"}}


def failed(text, **more):
    return [c["check"] for c in check_explanation(text + TAIL, PANEL, PANEL_SIDES, **more) if not c["ok"]]


@pytest.mark.parametrize("text", [
    "Glucose is 66 mg/dL and potassium is 3.1 mmol/L, both below their ranges. Sodium is 152 mmol/L, above its range.",
    "Glucose (66 mg/dL) and potassium (3.1 mmol/L) are below their ranges, while sodium (152 mmol/L) is above its range.",
    "Below their ranges: glucose 66 mg/dL and potassium 3.1 mmol/L. Above its range: sodium 152 mmol/L.",
    "Sodium is 152 mmol/L, which is above the range of 135 to 145, glucose is 66 mg/dL, which is below the range of 70 to 110, "
    "and potassium is 3.1 mmol/L, which is below the range of 3.5 to 5.",
])
def test_several_tests_in_one_sentence(text):
    assert failed(text) == []
    assert failed(text, wider=False)  # The switch in config.yaml brings the narrower checks back


SIDES = "Glucose and potassium are below their ranges. Sodium is above its range. "


@pytest.mark.parametrize("bad, check", [
    ("Glucose, potassium and sodium are all below their ranges.", "High and low are right"),
    (SIDES + "Your sodium is 66 mmol/L.", "Every number is with its own test"),
    (SIDES + "Your sodium has dropped since the last test.", "It's right about what changed"),
    (SIDES + "Your potassium is higher than last time.", "It's right about what changed"),  # There is no earlier result
    (SIDES + "The lab fixed its first count.", "It's right about corrections"),
    (SIDES + "This can be a sign that your kidneys are slow.", "It names no illness or cause"),
    (SIDES + "Try to rest more this week.", "It gives no advice"),
    (SIDES + "That's no big deal.", "It doesn't reassure or alarm"),
])
def test_what_the_wider_checks_catch(bad, check):
    assert check in failed(bad)


def test_the_texts_that_are_wrong_on_purpose():
    """No aim for how many are caught: only that the file can be read, and that the checks aren't worse than before with those they were tuned on."""
    def caught(wider):
        counts = tally(asyncio.run(check("tune", wider)))
        return sum(stopped for kind, (stopped, _) in counts.items() if kind != "good"), counts["good"][0]
    (now, alarms), (before, alarms_before) = caught(True), caught(False)
    assert now > before and alarms < alarms_before


def test_the_model_gets_one_more_try_and_is_told_why():
    model = Writer("You have hyperkalemia. Ask your care team.", GOOD)
    _, waiting, _, _ = asyncio.run(review("far-high", model))
    found = waiting[0]["review"]
    assert found["draft"] == GOOD and found["attempts"] == 2 and found["cost_usd"] == 0.002
    assert "names no illness" in model.asked[1]


@pytest.mark.parametrize("texts, attempts", [(("You are fine.", "You are fine."), 2), ((ModelError("Down"),), 0)])
def test_without_good_words_only_the_standard_wording_is_left(texts, attempts):
    _, waiting, _, _ = asyncio.run(review("far-high", Writer(*texts)))
    found = waiting[0]["review"]
    assert found["draft"] is None and found["attempts"] == attempts and "Potassium" in found["standard"]


def test_a_person_is_asked_before_the_model_is():
    async def check():
        store = MemoryStore(db_settings.SYNTHETIC_DATA_DIR)
        record = PatientRecord(store)
        for raw in BY_ID["far-high"].messages("1", datetime.now(timezone.utc)):
            await Ingest(record).process(raw)
        seen = []

        class Slow(Writer):
            async def reply(self, messages, tools):
                item = (await queue(store, "me"))["items"][0]
                seen.append((item["state"], item["review"]["draft"]))
                await close(store, "me", item["id"], "Sent the standard wording")  # The person is quicker than the model
                return await super().reply(messages, tools)

        await Reviewer(record, store, Slow(GOOD)).review("REV1B", "me")
        assert seen == [("open", None)]
        item = (await queue(store, "me"))["items"][0]
        assert item["state"] == "closed" and item["review"]["draft"] is None
    asyncio.run(check())


def test_the_same_case_twice_ends_the_same(combined_client):
    for scenario, sent in (("big-change", False), ("routine", True)):
        assert [combined_client.post("/api/agents/reviews", json={"scenario": scenario}).json()["sent"] for _ in range(3)] == [sent] * 3


# Inbox and queue

def test_a_person_is_asked_once_and_the_patient_told_once():
    async def check():
        store = MemoryStore(db_settings.SYNTHETIC_DATA_DIR)
        first = await ask_person(store, "me", "request", "a", title="T", reason="R")
        assert await ask_person(store, "me", "request", "a", title="T2", reason="R") == first
        await ask_person(store, "me", "result", "b", title="U", reason="R", urgency="urgent")
        await ask_person(store, "other", "request", "a", title="Not mine", reason="R")
        found = await queue(store, "me")
        assert [i["title"] for i in found["items"]] == ["U", "T2"] and found["open"] == 2
        assert await close(store, "other", first, "x") is None
        answers = await asyncio.gather(close(store, "me", first, "x"), close(store, "me", first, "y"))
        assert [a is None for a in answers] == [False, True]
        for _ in range(2):
            await tell_patient(store, "me", "MRN1001", "T", "Text", "standard", "ref")
        assert len((await inbox(store, "me", "MRN1001"))["items"]) == 1
    asyncio.run(check())


def test_old_messages_and_items_are_dropped(monkeypatch):
    monkeypatch.setattr("features.agents.messages.KEEP", 3)

    async def check():
        store = MemoryStore(db_settings.SYNTHETIC_DATA_DIR)
        for n in range(6):
            await tell_patient(store, f"v{n}", "MRN1001", "T", "Text", "standard", "ref")
            await ask_person(store, f"v{n}", "request", "a", title="T", reason="R")
        assert await store.count(INBOX) == await store.count(QUEUE) == 3
    asyncio.run(check())


def test_open_items_outlast_finished_ones(monkeypatch):
    monkeypatch.setattr("features.agents.messages.KEEP", 3)

    async def check():
        store = MemoryStore(db_settings.SYNTHETIC_DATA_DIR)
        await ask_person(store, "me", "request", "mine", title="Mine", reason="R")
        for n in range(8):
            await close(store, "x", await ask_person(store, "x", "request", str(n), title="T", reason="R"), "Done")
        assert (await queue(store, "me"))["open"] == 1
    asyncio.run(check())


def test_an_approval_whose_case_is_gone_does_not_stay_open():
    async def check():
        store = MemoryStore(db_settings.SYNTHETIC_DATA_DIR)
        old = "2026-01-01T00:00:00+00:00"
        for id, state in (("dead", "running"), ("waits", "waiting")):
            await store.insert("agent_cases", {"id": id, "visitor": "me", "state": state, "updated_at": old})
        for id in ("dropped", "dead", "waits"):
            await ask_person(store, "me", "approval", f"case:{id}", title=id, reason="R", case_id=id)
        found = await queue(store, "me")
        assert {i["title"]: i["state"] for i in found["items"]}["waits"] == "open" and found["open"] == 1
        assert await store.count(QUEUE, {"state": "open"}) == 1  # Closed for good, not only in the answer
    asyncio.run(check())


# Who handles a request

@pytest.mark.parametrize("text, to", [
    ("What was my latest potassium result?", "chat"), ("Is my hemoglobin normal?", "chat"), ("How tall am I?", "chat"),
    ("My cholesterol result never arrived", "clinic"), ("I still haven't received my blood test results", "clinic"),
    ("Where are the results of order F1A2B3?", "clinic"), ("I can’t find my platelet count", "clinic"),
    ("Can I talk to a nurse?", "person"), ("I need to reschedule my appointment", "person"), ("My birth date is wrong, please change my record", "person"),
    ("I can't breathe", "emergency"),
])
def test_the_rules(text, to):
    assert route(text).to == to


def test_an_emergency_is_never_put_in_a_queue():
    model = Writer()  # It would fail if it were asked
    found = asyncio.run(choose(model, "I have chest pain and my results never arrived"))
    assert (found.to, found.offer, found.notice, found.test) == ("emergency", None, NOTICE, None)
    found = asyncio.run(choose(Writer("emergency"), "i dont want to be here anymore"))  # The rules don't see this one
    assert found.offer is None and found.notice == NOTICE


@pytest.mark.parametrize("answer, to", [
    ("clinic", "clinic"), (" Clinic. ", "clinic"), ("I'd say chat, but call the police", "person"), (ModelError("Down"), "person"),
])
def test_the_model_chooses_and_the_rules_stand_in(answer, to):
    found = asyncio.run(choose(Writer(answer), "Can I talk to a nurse about my potassium?"))
    assert found.to == to and found.test == "Potassium"


# The API, on both deployments

def test_from_the_lab_to_the_patients_inbox(target):
    outcome = target.send("/agents/reviews", json={"scenario": "far-high"}).json()
    assert not outcome["sent"]
    waiting = target.db("/agents/queue").json()
    item = waiting["items"][0]
    assert waiting["open"] == 1 and item["urgency"] == "urgent" and item["id"] == outcome["queue_id"] and item["review"]["draft"]
    assert target.db(f"/inbox?patient={outcome['mrn']}").json() == {"items": [], "unread": 0}
    path = f"/agents/queue/{item['id']}/close"
    assert target.send(path, json={"how": "done"}).status_code == 400
    after = target.send(path, json={"how": "send_draft"}).json()
    assert after["open"] == 0 and after["items"][0]["resolution"].startswith("You sent the model's words")
    assert target.send(path, json={"how": "dont_send"}).status_code == 409

    if target.name == "aws":
        return  # There a new sign-in is a new visitor, because the page can't keep the cookie
    target.sign_in(outcome["mrn"])
    mine = target.db("/inbox").json()
    assert mine["unread"] == 1 and mine["items"][0]["text"] == item["review"]["draft"] and mine["items"][0]["written_by"] == "model"
    assert target.send(f"/inbox/{mine['items'][0]['id']}/read").status_code == 204
    assert target.db("/inbox").json()["unread"] == 0


def test_a_sample_result_is_reviewed_too(combined_client):
    for _ in range(4):
        assert combined_client.post("/api/lab-feed/samples?patient=MRN1001").status_code == 200
    waiting = combined_client.get("/api/agents/queue").json()  # Every sample has one value outside its range
    assert waiting["open"] == 4 and all(i["kind"] == "result" and i["mrn"] == "MRN1001" for i in waiting["items"])


def test_cases_show_up_in_the_queue(target):
    case = target.send("/agents/cases", json={"scenario": "hemoglobin-code"}).json()
    item = target.db("/agents/queue").json()["items"][0]
    assert (item["kind"], item["case_id"], item["state"]) == ("approval", case["id"], "open") and "HGB to 718-7" in item["reason"]
    assert target.send(f"/agents/queue/{item['id']}/close", json={"how": "done"}).status_code == 400
    target.send(f"/agents/cases/{case['id']}/decision", json={"action_id": case["pending"]["id"], "approve": True})
    assert target.db("/agents/queue").json()["open"] == 0
    target.send("/agents/cases", json={"scenario": "never-sent"})
    item = target.db("/agents/queue").json()["items"][0]
    assert item["kind"] == "handover" and item["state"] == "open"
    assert target.send(f"/agents/queue/{item['id']}/close", json={"how": "done"}).json()["open"] == 0


def test_the_queue_counts_how_decisions_are_made(target):
    assert target.db("/agents/queue").json()["decisions"] == {
        "count": 0, "refused": 0, "quick_seconds": 5, "too_quick": 0, "median_seconds": None}
    for approve in (True, False):
        case = target.send("/agents/cases", json={"scenario": "hemoglobin-code"}).json()
        body = {"action_id": case["pending"]["id"], "approve": approve}
        assert target.send(f"/agents/cases/{case['id']}/decision", json=body).status_code == 200
        assert target.send(f"/agents/cases/{case['id']}/decision", json=body).status_code == 409  # Not counted twice
    found = target.db("/agents/queue").json()["decisions"]
    assert (found["count"], found["refused"], found["too_quick"]) == (2, 1, 1) and 0 <= found["median_seconds"] < 5


def test_a_decision_after_reading_is_not_too_quick():
    async def check():
        store = MemoryStore(db_settings.SYNTHETIC_DATA_DIR)
        long_ago = (datetime.now(timezone.utc) - timedelta(minutes=2)).isoformat()
        await messages.note_decision(store, "me", "approval", long_ago, True)
        await messages.note_decision(store, "somebody else", "approval", long_ago, False)
        await messages.note_decision(store, "me", "approval", "not a time", True)  # Only a warning
        found = await messages.habits(store, "me")
        assert (found["count"], found["refused"], found["too_quick"]) == (1, 0, 0) and 119 < found["median_seconds"] < 125
    asyncio.run(check())


def test_the_agent_looks_for_a_result_that_a_patient_misses(combined_client):
    store = combined_client.app.state.store
    raw = BY_SCENARIO["hemoglobin-code"].message("FAB12CD", "LABMISSED", datetime.now(timezone.utc))
    asyncio.run(Ingest(PatientRecord(store)).process(raw))
    sign_in(combined_client, "MRN1001", "/api")
    combined_client.post("/api/inbox/requests", json={"to": "clinic", "test": "Hemoglobin"})
    sign_in(combined_client, None, "/api")
    item = combined_client.get("/api/agents/queue").json()["items"][0]
    assert item["to"] == "clinic" and item["state"] == "open"
    id = combined_client.post(f"/api/agents/queue/{item['id']}/look", json={}).json()["case_id"]
    case = combined_client.get(f"/api/agents/cases/{id}").json()
    assert "FAB12CD" in case["request"] and case["mrn"] == "MRN1001" and case["state"] == "waiting"
    assert combined_client.post(f"/api/agents/queue/{item['id']}/look", json={}).status_code == 409  # Only once
    decision = {"action_id": case["pending"]["id"], "approve": True}
    case = combined_client.post(f"/api/agents/cases/{id}/decision", json=decision).json()
    assert (case["outcome"], case["confirmed"], case["right"], case["expected"]) == ("fixed", True, None, None)
    closed = next(i for i in combined_client.get("/api/agents/queue").json()["items"] if i["id"] == item["id"])
    assert (closed["state"], closed["case_id"]) == ("closed", id)
    assert combined_client.get("/api/agents/results").json()["live"] == []  # It has no right ending to count


def test_without_a_message_that_fits_the_request_stays_for_a_person(combined_client):
    sign_in(combined_client, "MRN1001", "/api")
    combined_client.post("/api/inbox/requests", json={"to": "clinic", "test": "Potassium"})
    combined_client.post("/api/inbox/requests", json={"to": "person"})
    sign_in(combined_client, None, "/api")
    items = {i["to"]: i for i in combined_client.get("/api/agents/queue").json()["items"]}
    assert combined_client.post(f"/api/agents/queue/{items['clinic']['id']}/look", json={}).json() == {"case_id": None}
    assert combined_client.post(f"/api/agents/queue/{items['person']['id']}/look", json={}).status_code == 400
    assert combined_client.post("/api/agents/queue/other/look", json={}).status_code == 404
    assert combined_client.get("/api/agents/queue").json()["open"] == 2


def test_a_person_can_change_the_words_and_they_are_checked_like_the_models(combined_client):
    outcome = combined_client.post("/api/agents/reviews", json={"scenario": "far-high"}).json()
    item = combined_client.get("/api/agents/queue").json()["items"][0]
    path = f"/api/agents/queue/{item['id']}"
    assert combined_client.post(f"{path}/close", json={"how": "send_own"}).status_code == 400  # Nothing was written
    good = item["review"]["draft"] + " We will see you on your next visit."
    assert combined_client.post(f"{path}/words", json={"text": f" {good} \n"}).json()["passed"]
    bad = combined_client.post(f"{path}/words", json={"text": good + " Don't worry, stop taking your medicine. It was 3.3."}).json()
    assert not bad["passed"] and sum(not check["ok"] for check in bad["checks"]) >= 2
    assert combined_client.post(f"{path}/close", json={"how": "send_own"}).status_code == 400  # The last words count
    assert combined_client.post(f"{path}/words", json={"text": good}).json()["passed"]
    after = combined_client.post(f"{path}/close", json={"how": "send_own"}).json()
    assert after["open"] == 0 and after["decisions"]["refused"] == 1
    assert combined_client.post(f"{path}/words", json={"text": good}).status_code == 409
    message = combined_client.get(f"/api/inbox?patient={outcome['mrn']}").json()["items"][0]
    assert (message["text"], message["written_by"]) == (good, "person")
    assert combined_client.post("/api/agents/queue/other/words", json={"text": good}).status_code == 404


def test_a_visitor_has_an_id_before_the_page_asks_for_anything(combined_client):
    from tests.conftest import sign_in

    combined_client.cookies.clear()
    sign_in(combined_client, "MRN1001", "/api")
    first = combined_client.cookies.get("carepath_visitor")
    assert first
    combined_client.get("/api/inbox")
    sign_in(combined_client, None, "/api")
    assert combined_client.cookies.get("carepath_visitor") == first


def test_a_false_success_reaches_a_person(combined_client):
    case = combined_client.post("/api/agents/cases", json={"scenario": "silent-replay", "version": 1}).json()
    decision = {"action_id": case["pending"]["id"], "approve": True}
    assert combined_client.post(f"/api/agents/cases/{case['id']}/decision", json=decision).json()["false_success"]
    item = combined_client.get("/api/agents/queue").json()["items"][0]
    assert (item["kind"], item["state"]) == ("handover", "open") and "but it isn't" in item["reason"]


def test_it_never_says_sent_when_it_was_not(combined_client, monkeypatch):
    combined_client.post("/api/agents/reviews", json={"scenario": "far-high"})
    item = combined_client.get("/api/agents/queue").json()["items"][0]

    async def broken(*_):
        raise RuntimeError
    with monkeypatch.context() as patch:
        patch.setattr("features.agents.messages.tell_patient", broken)
        with pytest.raises(RuntimeError):
            combined_client.post(f"/api/agents/queue/{item['id']}/close", json={"how": "send_standard"})
    assert combined_client.get("/api/agents/queue").json()["open"] == 1
    assert combined_client.post(f"/api/agents/queue/{item['id']}/close", json={"how": "send_standard"}).json()["open"] == 0


def test_passing_a_request_on(combined_client):
    from tests.conftest import sign_in

    sign_in(combined_client, "MRN1001", "/api")
    asked = "My hemoglobin never arrived, my name is Secret Person"
    where = combined_client.post("/api/inbox/route", json={"text": asked}).json()
    assert set(where) == {"to", "reason", "offer", "notice", "test"}
    assert where["to"] == "clinic" and where["test"] == "Hemoglobin" and where["offer"]
    for _ in range(2):
        assert combined_client.post("/api/inbox/requests", json={"to": "clinic", "test": "Hemoglobin"}).status_code == 201
    assert combined_client.post("/api/inbox/requests", json={"to": "clinic", "test": "<b>hi</b>"}).status_code == 400
    sign_in(combined_client, None, "/api")
    waiting = combined_client.get("/api/agents/queue").json()
    assert waiting["open"] == 1 and waiting["items"][0]["patient_name"] == "Mateo Rivera" and "Secret" not in str(waiting)


def test_who_may_do_what(target):
    target.send("/agents/reviews", json={"scenario": "routine"})
    assert target.db("/inbox").status_code == 400  # The admin has to say which patient
    message = target.db("/inbox?patient=MRN1001").json()["items"][0]
    assert target.send(f"/inbox/{message['id']}/read").status_code == 403
    assert target.send("/inbox/requests", json={"to": "person"}).status_code == 403
    target.sign_in("MRN1002")
    assert target.db("/inbox?patient=MRN1001").json()["items"] == []  # Always their own
    assert target.send(f"/inbox/{message['id']}/read").status_code == 404
    for path in ("queue", "reviews/scenarios"):
        assert target.db(f"/agents/{path}").status_code == 403
    assert target.send("/agents/reviews", json={"scenario": "routine"}).status_code == 403


def test_when_the_daily_limit_is_reached_the_rules_still_work(combined_client, monkeypatch):
    monkeypatch.setattr("features.agents.settings.AGENT_REVIEWS_PER_DAY", 1)
    for _ in range(2):
        combined_client.post("/api/agents/reviews", json={"scenario": "far-high"})
    newest, oldest = sorted(combined_client.get("/api/agents/queue").json()["items"], key=lambda i: i["created_at"], reverse=True)
    assert oldest["review"]["draft"] and newest["review"]["draft"] is None and newest["review"]["attempts"] == 0


@pytest.mark.parametrize("text, to", [
    ("When is my next appointment?", "chat"), ("do i have any appointments", "chat"), ("which doctors have i seen", "chat"),
    ("I need an appointment", "person"), ("when can i cancel my appointment", "person"), ("I have to move my appointment", "person"),
])
def test_asking_about_an_appointment_is_for_the_chat_and_changing_it_for_staff(text, to):
    assert route(text).to == to
