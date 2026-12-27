"""The data hub's page: what the app passes on to the hub, and what it refuses. The hub is tests/fake_hub_service.py."""
import asyncio
import base64
import json
import time
from datetime import datetime, timedelta, timezone
from functools import partial
from random import Random

import httpx
import pytest
from fastapi import HTTPException

import features.data_hub as data_hub
from features.data_hub.client import HubClient, access
from features.data_hub.minutes import Minutes
from service_db_api.db.memory import MemoryStore
from tests.fake_hub_service import KEY, create_app, samples

URL = "http://localhost:9999"
ID = "11111111-2222-3333-4444-555555555555"


def switch_on(monkeypatch, transport):
    monkeypatch.setattr(data_hub.settings, "HUB_URL", URL)
    monkeypatch.setattr(data_hub.settings, "HUB_APP_KEY", KEY)
    for name in ("HUB_FILES_PER_MINUTE", "HUB_FILES_PER_DAY", "HUB_MINUTES_PER_DAY",
                 "HUB_MINUTES_PER_VISITOR", "HUB_FILES_PER_DAY_PER_VISITOR", "HUB_READS_PER_MINUTE"):
        monkeypatch.setattr(data_hub.settings, name, 0)
    monkeypatch.setattr(data_hub, "HubClient", partial(HubClient, transport=transport))


@pytest.fixture
def hub(monkeypatch):
    """Ask for this before `target`, so that the app starts with it."""
    fake = create_app(seconds=0)
    switch_on(monkeypatch, httpx.ASGITransport(fake))
    return fake


def post(target, path, body, **options):
    return target.send(f"/data-hub{path}", json=body, **options)


def test_off_without_the_settings(target):
    assert target.db("/data-hub/status").json() == {"available": False}
    for path in ("/overview", "/records", f"/records/{ID}", "/samples/hl7/good", "/topics/intake.hl7/messages"):
        assert target.db(f"/data-hub{path}").status_code == 404, path
    assert post(target, "/samples", {"kind": "hl7", "what": "good"}).status_code == 404
    assert post(target, "/files", {"name": "a", "text": "MSH"}).status_code == 404


@pytest.mark.parametrize("url, key", [
    ("", KEY), (URL, ""), (URL, "short"), ("http://hub.example.com", KEY), ("ftp://localhost", KEY), ("https://", KEY),
])
def test_settings_that_do_not_do(url, key):
    assert access(url, key) is None


@pytest.mark.parametrize("url", [URL, "https://hub.example.com", "http://hub.carepath.svc.cluster.local:8000/"])
def test_settings_that_do(url):
    assert access(url, KEY).url == url.rstrip("/")


@pytest.mark.parametrize("path", ["/status", "/overview", "/records", "/samples/hl7/good"])
def test_only_the_admin(hub, target, path):
    target.sign_in("MRN1001")
    assert target.db(f"/data-hub{path}").status_code == 403
    assert post(target, "/samples", {"kind": "hl7", "what": "good"}).status_code == 403
    target.forget()
    assert target.db(f"/data-hub{path}").status_code == 401
    assert not hub.state.calls


def test_the_calls_of_the_contract(hub, target):
    assert target.db("/data-hub/status").json() == {"available": True}
    assert not hub.state.calls  # Asking whether there is a hub doesn't wake it
    sent = post(target, "/samples", {"kind": "claim", "what": "mistakes"})
    assert sent.status_code == 202
    id = sent.json()["records"][0]
    assert target.db("/data-hub/overview").json()["counts"]["claim"] == {"rejected": 1}
    listed = target.db("/data-hub/records?kind=claim&status=rejected&limit=10").json()
    assert [r["id"] for r in listed["records"]] == [id]
    record = target.db(f"/data-hub/records/{id}").json()
    assert record["reasons"] and record["raw"].startswith("ISA*")
    assert target.db("/data-hub/topics/intake.claims/messages?limit=3").json()["messages"][0]["record_id"] == id
    assert target.db("/data-hub/samples/eligibility/good").json()["name"] == "eligibility-good.csv"
    new = post(target, f"/records/{id}/replay", {"raw": samples("claim", "good")[1][0]})
    assert new.status_code == 202 and new.json()["id"] != id
    again = post(target, f"/records/{id}/replay", {"raw": record["raw"]})
    assert again.status_code == 409 and "any more" in again.json()["detail"]
    other = post(target, "/samples", {"kind": "hl7", "what": "mistakes"}).json()["records"][1]
    assert post(target, f"/records/{other}/dismiss", {"note": "A test"}).status_code == 200
    file = post(target, "/files", {"name": "mine.hl7", "text": samples("hl7", "good")[1][0]})
    assert file.status_code == 202 and file.json()["kind"] == "hl7"
    assert post(target, "/files", {"name": "x", "text": "hello"}).status_code == 422
    assert {path for _, path, *_ in hub.state.calls} >= {"/v1/files", "/v1/samples", "/v1/overview", "/v1/records"}
    raw = json.loads(next(body for method, path, _, _, body in hub.state.calls if path == "/v1/files"))["text"]
    assert "\r" in raw  # A message keeps its segment ends on the way


def test_our_own_headers_only(hub, target):
    mine = {"X-Workspace": "b" * 64, "X-User": "root", "Cookie": "secret=1", "X-Extra": "no"}
    target.db("/data-hub/status")
    target.browser.get(f"{target.prefix}/data-hub/overview", headers={"X-Workspace": "b" * 64, "X-User": "root", "X-Extra": "no"})
    headers = hub.state.calls[-1][2]
    assert headers["authorization"] == f"Bearer {KEY}" and headers["x-user"] == "admin"
    assert len(headers["x-workspace"]) == 64 and headers["x-workspace"] != mine["X-Workspace"]
    assert not {"cookie", "x-extra", "x-serverless-authorization"} & set(headers)
    target.db("/data-hub/records")
    assert hub.state.calls[-1][2]["x-workspace"] == headers["x-workspace"]  # The same visitor, the same workspace


@pytest.mark.parametrize("path", [
    "/records/1", "/records/..%2Foverview", "/records?kind=other", "/records?status=gone", "/records?limit=0",
    "/records?limit=1000", "/records?before=x", "/topics/__consumer_offsets/messages", "/topics/intake.hl7/messages?limit=999",
    "/samples/hl7/repeat", "/samples/other/good",
])
def test_what_is_not_passed_on(hub, target, path):
    assert target.db(f"/data-hub{path}").status_code in (404, 422)
    assert not hub.state.calls


def test_files_that_are_too_big(hub, target, monkeypatch):
    monkeypatch.setattr(data_hub.settings, "HUB_MAX_FILE_BYTES", 100)
    for text in ("x" * 101, "é" * 51, "x" * 100_000):
        answer = post(target, "/files", {"name": "big", "text": text})
        assert answer.status_code == 413 and "100 bytes" in answer.json()["detail"]
    assert post(target, f"/records/{ID}/replay", {"raw": "x" * 101}).status_code == 413
    assert target.send("/data-hub/files", content=b"{not json").status_code == 422
    assert not hub.state.calls


@pytest.mark.parametrize("setting, words", [("HUB_FILES_PER_MINUTE", "wait a minute"), ("HUB_FILES_PER_DAY", "tomorrow")])
def test_limits_on_files_and_replays(hub, target, monkeypatch, setting, words):
    monkeypatch.setattr(data_hub.settings, setting, 2)
    assert post(target, "/samples", {"kind": "hl7", "what": "good"}).status_code == 202
    assert post(target, f"/records/{ID}/replay", {"raw": "x"}).status_code == 404  # Counted, though there is no such record
    calls = len(hub.state.calls)
    refused = post(target, "/files", {"name": "a.hl7", "text": "MSH"})
    assert refused.status_code == 429 and words in refused.json()["detail"]
    assert len(hub.state.calls) == calls
    assert target.db("/data-hub/records").status_code == 200  # Reading goes on


def test_the_minutes_of_the_day(hub, target, monkeypatch):
    monkeypatch.setattr(data_hub.settings, "HUB_MINUTES_PER_DAY", 10)  # Less than one start takes
    answer = target.db("/data-hub/overview")
    assert answer.status_code == 503 and "tomorrow" in answer.json()["detail"]
    assert post(target, "/samples", {"kind": "hl7", "what": "good"}).status_code == 503
    assert not hub.state.calls
    assert target.db("/data-hub/status").json() == {"available": True}


class Clock:
    def __init__(self):
        self.now = datetime(2026, 1, 5, 12, 0, tzinfo=timezone.utc)

    def __call__(self):
        return self.now

    def on(self, **time):
        self.now += timedelta(**time)


def count(store, clock, per_day=10**6, address="1.2.3.4", per_visitor=0, **options):
    """A new meter each time: the counts are in the store."""
    return Minutes(store, clock).use(per_day, address, per_visitor, **options)


async def counted(store, key="hub"):
    return (await store.find_one("hub_minutes", {"key": key}))["minutes"]


def test_how_minutes_are_counted():
    async def scenario():
        store, clock = MemoryStore(data_dir="nowhere"), Clock()

        async def used(limit=1000):
            await count(store, clock, limit)
            return await counted(store)

        assert await used() == 16  # This minute, and the idle time after it
        clock.on(seconds=30)
        assert await used() == 16
        clock.on(minutes=14)  # The instance stayed up all along
        assert await used() == 30
        clock.on(minutes=40)  # It had stopped
        assert await used() == 46
        assert await used(limit=46) == 46  # The last minute may be used up to its end
        clock.on(minutes=1)
        with pytest.raises(HTTPException) as refused:
            await used(limit=46)
        assert refused.value.status_code == 503
        await count(store, clock, 46, refuse=False)  # A call that was under way still counts
        assert await counted(store) == 47
        clock.on(days=1)
        assert await used(limit=46) == 16  # A new day

    asyncio.run(scenario())


def up_by_day(calls):
    """How long the instance really was up on each day: from each call until 15 minutes after it."""
    spans = []
    for call in sorted(calls):
        end = call + timedelta(minutes=15)
        if spans and call <= spans[-1][1]:
            spans[-1][1] = end
        else:
            spans.append([call, end])
    days = {}
    for start, end in spans:
        while start < end:
            midnight = datetime.combine(start.date() + timedelta(days=1), datetime.min.time(), timezone.utc)
            day = start.date().isoformat()
            days[day] = days.get(day, 0) + (min(end, midnight) - start).total_seconds() / 60
            start = midnight
    return days


def gaps(seed):
    random = Random(seed)
    return [random.choice([random.uniform(0, 3), random.uniform(10, 20), random.uniform(20, 90)]) * 60 for _ in range(200)]


@pytest.mark.parametrize("seconds", [
    [14 * 60] * 43, [14 * 60 + 59] * 40, [15 * 60 + 1] * 40, [16 * 60] * 40, [3] * 2000, [61] * 300,
    [1, 1, 1, 40 * 60] * 20, gaps(1), gaps(2), gaps(3),
], ids=["every-14", "almost-15", "just-over-15", "every-16", "busy", "every-minute", "bursts", "random-1", "random-2", "random-3"])
def test_the_count_is_never_under_the_time_up(seconds):
    async def scenario():
        store, clock = MemoryStore(data_dir="nowhere"), Clock()
        clock.now = datetime(2026, 1, 5, 20, 0, 59, tzinfo=timezone.utc)  # So that some patterns pass midnight
        calls, seen = [], {}
        for gap in [0, *seconds]:
            clock.on(seconds=gap)
            await count(store, clock)
            calls.append(clock.now)
            seen[clock.now.date().isoformat()] = await counted(store)
        true = up_by_day(calls)
        for day, minutes in seen.items():
            assert true[day] <= minutes <= true[day] * 1.1 + 17, day

    asyncio.run(scenario())


def test_a_call_every_14_minutes_cannot_keep_it_up_for_hours():
    async def scenario():
        store, clock, calls = MemoryStore(data_dir="nowhere"), Clock(), []
        for _ in range(100):
            try:
                await count(store, clock, 60)
                calls.append(clock.now)
            except HTTPException:
                pass
            clock.on(minutes=14)
        assert all(40 < minutes <= 60 for minutes in up_by_day(calls).values())  # On each of the two days

    asyncio.run(scenario())


def test_each_visitor_has_a_share_of_the_minutes():
    async def scenario():
        store, clock = MemoryStore(data_dir="nowhere"), Clock()

        def call(address):
            return count(store, clock, 100, address, 30)

        for _ in range(15):
            await call("1.1.1.1")
            clock.on(minutes=1)
        with pytest.raises(HTTPException) as refused:
            await call("1.1.1.1")
        assert refused.value.status_code == 429 and "your share" in refused.value.detail
        before = await counted(store)
        await call("2.2.2.2")  # Somebody else goes on
        assert await counted(store) == before + 1
        assert "1.1.1.1" not in str(await store.find("hub_minutes"))  # Addresses are kept as hashes

    asyncio.run(scenario())


def test_each_visitor_has_a_share_of_the_files_and_reads(hub, target, monkeypatch):
    monkeypatch.setattr(data_hub.settings, "TRUST_X_FORWARDED_FOR", True)
    monkeypatch.setattr(data_hub.settings, "HUB_FILES_PER_DAY_PER_VISITOR", 1)
    monkeypatch.setattr(data_hub.settings, "HUB_FILES_PER_DAY", 2)
    monkeypatch.setattr(data_hub.settings, "HUB_READS_PER_MINUTE", 2)

    def send(address):
        return post(target, "/samples", {"kind": "hl7", "what": "good"}, headers={"X-Forwarded-For": address})

    def read(address):
        return target.browser.get(f"{target.prefix}/data-hub/records", headers={"X-Forwarded-For": address})

    assert send("1.1.1.1").status_code == 202
    refused = send("1.1.1.1")
    assert refused.status_code == 429 and "your share" in refused.json()["detail"]
    assert send("2.2.2.2").status_code == 202  # The refused one used none of everyone's two
    assert "daily limit" in send("3.3.3.3").json()["detail"]
    assert [read("1.1.1.1").status_code for _ in range(3)] == [200, 200, 429]
    assert read("2.2.2.2").status_code == 200
    calls = len(hub.state.calls)
    assert read("1.1.1.1").status_code == 429 and len(hub.state.calls) == calls


def answering(monkeypatch, handler):
    switch_on(monkeypatch, httpx.MockTransport(handler))


def too_slow(request):
    raise httpx.ReadTimeout("slow", request=request)


def down(request):
    raise httpx.ConnectError("down", request=request)


@pytest.mark.parametrize("handler, status, words", [
    (lambda r: httpx.Response(422, json={"detail": "Not one of the three"}), 422, "Not one of the three"),
    (lambda r: httpx.Response(409, json={"detail": "Already done"}), 409, "Already done"),
    (lambda r: httpx.Response(401, json={"detail": "Wrong key SECRET"}), 502, "could not do that"),
    (lambda r: httpx.Response(403, text="<html>Forbidden</html>"), 502, "could not do that"),
    (lambda r: httpx.Response(422, json={"detail": [{"msg": "SECRET"}]}), 502, "could not do that"),
    (lambda r: httpx.Response(500, json={"detail": "Traceback SECRET"}), 502, "could not do that"),
    (lambda r: httpx.Response(503, text="SECRET"), 503, "could not do that"),
    (lambda r: httpx.Response(200, text="not JSON"), 502, "could not do that"),
    (too_slow, 503, "still be starting"),
    (down, 502, "could not do that"),
])
def test_what_goes_wrong_at_the_hub(handler, status, words, request, monkeypatch):
    answering(monkeypatch, handler)
    client = request.getfixturevalue("combined_client")
    answer = client.get("/api/data-hub/overview")
    assert answer.status_code == status and words in answer.json()["detail"] and "SECRET" not in answer.text


def test_the_first_call_has_longer():
    async def scenario():
        seen = []

        def handler(request):
            seen.append(request.extensions["timeout"]["read"])
            return httpx.Response(200, json={})

        client = HubClient(access(URL, KEY), 30, 90, httpx.MockTransport(handler))
        await client.ask("GET", "/v1/overview", "a" * 64, "admin")
        await client.ask("GET", "/v1/overview", "a" * 64, "admin")
        assert seen == pytest.approx([90, 30], abs=1)
        await client.close()

    asyncio.run(scenario())


def test_a_google_token_on_cloud_run():
    async def scenario():
        claims = base64.urlsafe_b64encode(json.dumps({"exp": time.time() + 3600}).encode()).decode().rstrip("=")
        token, asked, sent = f"head.{claims}.sign", [], []

        def handler(request):
            if request.url.host == "metadata.google.internal":
                assert request.headers["metadata-flavor"] == "Google" and "authorization" not in request.headers
                asked.append(request.url.params["audience"])
                return httpx.Response(200, text=token)
            sent.append(request.headers)
            return httpx.Response(200, json={})

        client = HubClient(access("https://hub-abc-uc.a.run.app", KEY), 30, 90, httpx.MockTransport(handler))
        for _ in range(2):
            await client.ask("GET", "/v1/overview", "a" * 64, "admin")
        assert asked == ["https://hub-abc-uc.a.run.app"]  # Kept until shortly before it expires
        assert sent[0]["x-serverless-authorization"] == f"Bearer {token}" and sent[0]["authorization"] == f"Bearer {KEY}"
        client._token = (token, 0)
        await client.ask("GET", "/v1/overview", "a" * 64, "admin")
        assert len(asked) == 2
        await client.close()

    asyncio.run(scenario())


def on_cloud_run(answers, start_timeout=90):
    """A client of a hub on Cloud Run, and what it sent there. The hub gives these answers in turn, the last one again and again."""
    sent = []

    def handler(request):
        sent.append(request.content)
        return answers[min(len(sent), len(answers)) - 1]

    client = HubClient(access("https://hub.a.run.app", KEY), 30, start_timeout, httpx.MockTransport(handler))
    client._token = ("token", time.time() + 3600)
    return client, sent


def test_what_cloud_run_refuses_while_the_hub_starts_is_sent_again(monkeypatch):
    monkeypatch.setattr("features.data_hub.client.RETRY_SECONDS", 0)
    refused = httpx.Response(500, html="<title>500 Server Error</title>The request was aborted")
    client, sent = on_cloud_run([refused, httpx.Response(429, html="Rate exceeded."), httpx.Response(202, json={"records": 3})])
    assert asyncio.run(client.ask("POST", "/v1/samples", "a" * 64, "admin", body={"kind": "hl7"})) == {"records": 3}
    assert len(sent) == 3 and len(set(sent)) == 1


@pytest.mark.parametrize("answer", [httpx.Response(500, text="Internal Server Error"), httpx.Response(500, json={"detail": "no"}),
                                    httpx.Response(503, html="It may have reached the hub")])
def test_what_the_hub_may_have_seen_is_not_sent_again(answer):
    client, sent = on_cloud_run([answer])
    with pytest.raises(HTTPException):
        asyncio.run(client.ask("POST", "/v1/samples", "a" * 64, "admin"))
    assert len(sent) == 1


def test_a_hub_that_never_starts_is_given_up_on():
    client, sent = on_cloud_run([httpx.Response(500, html="aborted")], start_timeout=0.5)
    with pytest.raises(HTTPException) as gave_up:
        asyncio.run(client.ask("GET", "/v1/overview", "a" * 64, "admin"))
    assert gave_up.value.status_code == 503 and "starting" in gave_up.value.detail and len(sent) == 1


def test_no_token_no_call():
    async def scenario():
        calls = []

        def handler(request):
            calls.append(request.url.host)
            return httpx.Response(404)

        client = HubClient(access("https://hub.a.run.app", KEY), 30, 90, httpx.MockTransport(handler))
        with pytest.raises(HTTPException) as refused:
            await client.ask("GET", "/v1/overview", "a" * 64, "admin")
        assert refused.value.status_code == 503 and calls == ["metadata.google.internal"]
        await client.close()

    asyncio.run(scenario())
