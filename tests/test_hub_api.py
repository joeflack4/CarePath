"""The data hub's API and MLLP listener. Runs only when TEST_POSTGRES_URL is set."""
import asyncio
import time
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient

from features.lab_feed import mllp as framing
from service_hub import mllp, records, samples
from service_hub.api import create_app
from test_hub_pipeline import KEY, OTHER, WORKSPACE, Hub, claim, good, hub, pytestmark  # noqa: F401

HEADERS = {"Authorization": f"Bearer {KEY}", "X-Workspace": WORKSPACE, "X-User": "admin"}


@pytest.fixture
def client(hub):  # noqa: F811
    with TestClient(create_app(hub.settings, hub.broker, background=False), headers=HEADERS) as client:
        yield client


def send(client, kind, what="good", **headers):
    answer = client.post("/v1/samples", json={"kind": kind, "what": what}, headers=headers)
    assert answer.status_code == 202, answer.text
    return answer.json()


def rejected_claim(hub, client):  # noqa: F811
    ids = send(client, "claim", "mistakes")["records"]
    hub.process("claim")
    return ids[1]


def test_the_key_the_workspace_and_the_sizes(hub, client):  # noqa: F811
    assert client.get("/api/health", headers={"Authorization": ""}).status_code == 200
    assert client.get("/api/ready").json() == {"database": True, "kafka": True, "airflow": False}
    for headers, status in (({"Authorization": "Bearer wrong"}, 401), ({"Authorization": KEY}, 401), ({"X-Workspace": "short"}, 400),
                            ({"X-Workspace": "a" * 31 + "-"}, 400)):
        answer = client.get("/v1/records", headers=headers)
        assert answer.status_code == status and set(answer.json()) == {"detail"}
    assert client.post("/v1/files", json={"name": "a", "text": "x" * 200_001, "kind": "hl7"}).status_code == 413
    assert client.post("/v1/files", content=b"x" * 2_000_000).status_code == 413
    assert client.post("/v1/files", json={"name": "a", "text": "hello"}).status_code == 422
    answer = client.post("/v1/files", json={"name": "a", "text": "secret-words", "kind": "pdf"})
    assert answer.status_code == 422 and "secret-words" not in answer.text
    assert client.post("/v1/files", json={"name": "a", "text": "MSH|x\n" * 201}).status_code == 413
    assert client.get("/v1/records/nonsense").status_code == 404
    assert client.get("/nowhere").json() == {"detail": "Not Found"}


def test_no_key_no_start(hub):  # noqa: F811
    hub.settings.HUB_APP_KEY = ""
    with pytest.raises(ValueError):
        create_app(hub.settings, hub.broker)


def test_a_file_its_records_and_the_overview(hub, client):  # noqa: F811
    text = samples.sample("claim", "good")[1]
    sent = client.post("/v1/files", json={"name": "mine\x00.x12", "text": text}).json()
    assert sent["kind"] == "claim" and len(sent["records"]) == 3
    hub.process("claim")
    listed = client.get("/v1/records", params={"kind": "claim", "limit": 2}).json()
    assert listed["more"] is True and [r["line"] for r in listed["records"]] == [3, 2]
    assert "raw" not in listed["records"][0] and listed["records"][0]["file_name"] == "mine.x12"
    rest = client.get("/v1/records", params={"before": listed["records"][-1]["id"]}).json()
    assert [r["id"] for r in rest["records"]] == sent["records"][:1] and rest["more"] is False
    record = client.get(f"/v1/records/{sent['records'][0]}").json()
    assert record["raw"].startswith("ISA") and record["parsed"]["claim_number"] and record["resources"][0]["resourceType"] == "Claim"
    assert [e["what"] for e in record["events"]][-1] == "loaded" and record["attempts"][0]["attempt"] == 1
    assert record["topic"] == "intake.claims" and record["offset"] is not None
    overview = client.get("/v1/overview").json()
    assert overview["counts"]["claim"] == {"loaded": 3} and overview["ready"]["kafka"]
    assert {t["name"]: (t["messages"], t["waiting"]) for t in overview["topics"]}["intake.claims"] == (3, 0)
    assert overview["runs"][0]["dag"] == "claims" and overview["checks"] == {
        "at": None, "passed": 0, "failed": 0, "warned": 0, "tests": []}
    hub.dbt(("known_patient", "error", []))
    hub.step("quarantine")
    assert client.get("/v1/overview").json()["checks"]["passed"] == 1
    found = client.get("/v1/topics/intake.claims/messages").json()["messages"]
    assert len(found) == 3 and found[0]["record_id"] in sent["records"] and found[0]["raw"].startswith("ISA")
    assert client.get("/v1/topics/other/messages").status_code == 404


def test_each_visitor_sees_only_their_own(hub, client):  # noqa: F811
    record = send(client, "claim")["records"][0]
    other = {"X-Workspace": OTHER}
    assert client.get("/v1/records", headers=other).json()["records"] == []
    assert client.get(f"/v1/records/{record}", headers=other).status_code == 404
    assert client.post(f"/v1/records/{record}/dismiss", headers=other).status_code == 404
    assert client.post(f"/v1/records/{record}/replay", headers=other, json={"raw": "x"}).status_code == 404
    assert client.get("/v1/topics/intake.claims/messages", headers=other).json() == {"messages": []}
    assert client.get("/v1/records", headers=other, params={"before": record}).json()["records"] == []
    assert client.post("/v1/samples", json={"kind": "claim", "what": "repeat"}, headers=other).status_code == 422


@pytest.mark.parametrize("kind", ["hl7", "eligibility", "claim"])
def test_the_last_good_sample_again(hub, client, kind):  # noqa: F811
    first = send(client, kind)["records"]
    hub.process(kind)
    for _ in range(2):
        again = send(client, kind, "repeat")["records"]
        hub.process(kind)
        assert len(again) == len(first) and hub.statuses(again) == ["duplicate"] * len(first)
    name = client.get(f"/v1/samples/{kind}/good").json()["name"]
    assert name.startswith(f"{kind}-good.")


def test_fix_and_replay(hub, client):  # noqa: F811
    old = rejected_claim(hub, client)
    raw = client.get(f"/v1/records/{old}").json()["raw"].replace("*999.00*", "*188.00*")
    answer = client.post(f"/v1/records/{old}/replay", json={"raw": raw})
    assert answer.status_code == 202
    new = answer.json()["id"]
    hub.process("claim")
    record = client.get(f"/v1/records/{new}").json()
    assert record["status"] == "loaded" and record["attempt"] == 2 and record["replay_of"] == old and record["line"] == 2
    assert [a["id"] for a in record["attempts"]] == [old, new]
    assert record["events"][0]["what"] == "edited" and record["events"][0]["who"] == "admin"
    before = client.get(f"/v1/records/{old}").json()
    assert before["status"] == "replayed" and before["replaced_by"] == new and "*999.00*" in before["raw"]
    assert client.post(f"/v1/records/{old}/replay", json={"raw": raw}).status_code == 409
    assert client.post(f"/v1/records/{new}/dismiss").status_code == 409


def test_two_who_replay_at_once_give_one_attempt(hub, client):  # noqa: F811
    for _ in range(3):
        old = rejected_claim(hub, client)
        with ThreadPoolExecutor(2) as both:
            answers = list(both.map(lambda _: client.post(f"/v1/records/{old}/replay", json={"raw": claim()}), range(2)))
        assert sorted(a.status_code for a in answers) == [202, 409]
        assert hub.query("SELECT count(*) FROM hub.records WHERE replay_of::text = $1", old)[0][0] == 1


def test_dismiss(hub, client):  # noqa: F811
    old = rejected_claim(hub, client)
    assert client.post(f"/v1/records/{old}/dismiss", json={"note": "not ours"}).status_code == 200
    record = client.get(f"/v1/records/{old}").json()
    assert record["status"] == "dismissed" and record["events"][-1]["detail"] == {"note": "not ours"}
    assert client.post(f"/v1/records/{old}/dismiss").status_code == 409


def test_taken_even_when_kafka_is_down(hub, client):  # noqa: F811
    hub.broker.up = False
    sent = send(client, "claim")
    assert hub.statuses(sent["records"]) == ["received"] * 3
    assert client.get("/v1/topics/intake.claims/messages").status_code == 503
    assert client.get("/v1/overview").json()["ready"]["kafka"] is False


def test_an_error_leaves_as_words(hub, client, monkeypatch):  # noqa: F811
    async def broken(*_):
        raise RuntimeError("secret-words")

    monkeypatch.setattr(records, "add_file", broken)
    answer = client.post("/v1/samples", json={"kind": "claim", "what": "good"})
    assert answer.status_code == 500 and answer.json() == {"detail": "Something went wrong"}


def test_mllp_says_aa_only_when_kafka_has_it(hub):  # noqa: F811
    async def talk(pool):
        async with framing.listen(mllp.handler(pool, hub.broker, hub.settings), 0) as port:
            answers = await framing.send(port, [good("hl7")[0].replace("\n", "\r"), "nonsense"])
            hub.broker.up = False
            answers += await framing.send(port, [good("hl7")[0]])
        return answers

    answers = hub.run(talk)
    assert ["MSA|AA" in answers[0], "MSA|AR" in answers[1], "MSA|AE" in answers[2]] == [True] * 3
    rows = hub.query("SELECT status, workspace FROM hub.records ORDER BY received_at")
    assert [(r["status"], r["workspace"]) for r in rows] == [("queued", records.MLLP_WORKSPACE), ("received", records.MLLP_WORKSPACE)]
    hub.broker.up = True
    hub.process("hl7")
    assert hub.query("SELECT count(*) FROM hub.records WHERE status = 'loaded'")[0][0] == 1


def test_a_busy_workspace_answers_429_and_holds_no_connection(hub, client, monkeypatch):  # noqa: F811
    old = rejected_claim(hub, client)

    async def while_held(pool):
        async with pool.acquire() as connection, connection.transaction():
            await records.lock_workspace(connection, WORKSPACE)
            with ThreadPoolExecutor(12) as many:  # More than the API's pool has connections
                jobs = [many.submit(client.post, "/v1/samples", json={"kind": "claim", "what": "good"}) for _ in range(10)]
                jobs.append(many.submit(client.post, f"/v1/records/{old}/replay", json={"raw": claim()}))
                seen = many.submit(client.get, "/v1/records")
                return await asyncio.to_thread(lambda: ([job.result() for job in jobs], seen.result()))

    started = time.monotonic()
    answers, listing = hub.run(while_held)
    assert [a.status_code for a in answers] == [429] * 11 and listing.status_code == 200 and time.monotonic() - started < 10
    assert answers[0].json() == {"detail": "Another file of yours is still being stored. Try again in a moment"}
    send(client, "claim")


def test_a_short_wait_for_the_lock_is_not_an_error(hub, client):  # noqa: F811
    async def held_briefly(pool):
        async with pool.acquire() as connection, connection.transaction():
            await records.lock_workspace(connection, WORKSPACE)
            job = one.submit(send, client, "claim")
            await asyncio.sleep(0.3)
        return job

    with ThreadPoolExecutor(1) as one:
        assert hub.run(held_briefly).result()["records"]


def test_reads_of_kafka_are_few_at_once_and_the_overviews_are_kept(hub, client, monkeypatch):  # noqa: F811
    running, most, calls = [], [], []
    size, newest = hub.broker.size, hub.broker.newest

    def slow(call, *values):
        running.append(1)
        most.append(len(running))
        calls.append(call.__name__)
        time.sleep(0.05)
        running.pop()
        return call(*values)

    monkeypatch.setattr(hub.broker, "size", lambda *values: slow(size, *values))
    monkeypatch.setattr(hub.broker, "newest", lambda *values: slow(newest, *values))
    paths = ["/v1/overview"] * 8 + ["/v1/topics/intake.claims/messages"] * 8
    with ThreadPoolExecutor(16) as many:
        assert {a.status_code for a in many.map(client.get, paths)} == {200}
    assert max(most) <= 2 and calls.count("size") == 3 and calls.count("newest") == 8
