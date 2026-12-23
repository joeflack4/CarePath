"""The limit for each account, on both deployments (docs/design-rate-limits.md)."""
import asyncio
import os
import uuid

import pytest
from fastapi.testclient import TestClient

from carepath_common.access import User
from carepath_common.limits import network
from carepath_common.settings import file_values
from features.agents import settings as agent_settings
from features.auth import settings as auth_settings
from features.limits import Settings, policy, settings
from features.limits.accounts import LIMITS, Accounts
from service_chat.config import settings as chat_settings
from service_combined.app import create_app as create_combined_app
from service_combined.config import settings as combined_settings
from service_db_api.db.memory import MemoryStore
from tests.conftest import sign_in

HOUR = 3600
RULES = policy.Rules(3, 2, (1 * HOUR, 2 * HOUR, 6 * HOUR, 24 * HOUR))
MINE = User("patient", "MRN1001")


class Clock:
    def __init__(self):
        self.now = 1_800_000_000.0

    def __call__(self):
        return self.now


class Visitor:
    """Asks the policy, with a clock that only the test moves."""

    def __init__(self, rules=RULES):
        self.record, self.rules, self.clock = policy.EMPTY, rules, Clock()

    def wait(self, hours):
        self.clock.now += hours * HOUR

    def ask(self, times=1):
        answers = []
        for _ in range(times):
            self.record, allowed = policy.ask(self.record, self.rules, self.clock.now)
            answers.append(allowed)
        return answers

    @property
    def usage(self):
        return policy.describe(self.record, self.rules, self.clock.now)

    def offend(self):
        assert self.ask(4) == [True, True, True, False]


# The rules

def test_the_hour_starts_with_the_first_question_and_refreshes_as_a_whole():
    visitor = Visitor()
    assert (visitor.usage["used"], visitor.usage["resets_in"], visitor.usage["resets_at"]) == (0, None, None)
    visitor.ask()
    visitor.wait(0.5)
    visitor.ask(2)
    assert (visitor.usage["used"], visitor.usage["left"], visitor.usage["resets_in"]) == (3, 0, HOUR // 2)
    assert visitor.usage["state"] == "ok"  # Using all of them is no offense
    visitor.wait(0.5)
    assert visitor.usage["used"] == 0
    assert visitor.ask(3) == [True] * 3


def test_each_repeat_blocks_for_longer_and_the_last_one_pauses():
    visitor = Visitor()
    for step, hours in enumerate((1, 2, 6, 24), 1):
        visitor.offend()
        usage = visitor.usage
        assert (usage["state"], usage["offense"], usage["blocked_for"], usage["left"]) == ("blocked", step, hours * HOUR, 0)
        visitor.wait(hours)
        assert visitor.usage["state"] == "ok"
        visitor.wait(hours - 0.01)  # Just within the time that counts as a repeat
    visitor.offend()
    assert (visitor.usage["state"], visitor.usage["offense"]) == ("paused", 5)
    assert visitor.usage["blocked_until"] is visitor.usage["blocked_for"] is visitor.usage["resets_in"] is None
    visitor.wait(24 * 365)
    assert visitor.ask() == [False] and visitor.usage["state"] == "paused"


@pytest.mark.parametrize("offenses, hours", [(1, 1), (2, 2), (3, 6), (4, 24)])
def test_staying_clear_for_as_long_as_the_block_starts_over(offenses, hours):
    visitor = Visitor()
    for block in (1, 2, 6, 24)[:offenses]:
        visitor.offend()
        visitor.wait(block)
    visitor.wait(hours)
    assert visitor.usage["offense"] == 0
    visitor.offend()
    assert visitor.usage["blocked_for"] == HOUR


def test_asking_during_a_block_changes_nothing():
    visitor = Visitor()
    visitor.offend()
    visitor.wait(0.5)
    assert visitor.ask(50) == [False] * 50
    assert (visitor.usage["offense"], visitor.usage["blocked_for"]) == (1, HOUR // 2)
    visitor.wait(0.5)
    assert visitor.ask() == [True]


@pytest.mark.parametrize("text", ["", "1,,2", "0", "-1", "soon", "nan", "inf"])
def test_block_hours_must_make_sense(text):
    with pytest.raises(ValueError):
        Settings(CHAT_BLOCK_HOURS=text)


# Whom it counts, and where it's kept

def accounts(store=None, clock=None, **options):
    return Accounts(store or MemoryStore("unused"), lambda: RULES, clock=clock or Clock(), **options)


def test_one_visitor_does_not_lock_others_out():
    async def run():
        counted = accounts()
        for _ in range(4):
            last = await counted.ask(MINE, "9.9.9.9")
        assert not last.allowed
        assert (await counted.ask(MINE, "8.8.8.8")).allowed  # Someone else who chose the same patient
        assert (await counted.ask(User("admin"), "9.9.9.9")).allowed
    asyncio.run(run())


def test_an_ipv6_network_is_one_address():
    assert network("2001:db8:1:2::1") == network("2001:db8:1:2:ffff::9") != network("2001:db8:1:3::1")
    assert network("::ffff:9.9.9.9") == network("9.9.9.9") == "9.9.9.9"
    assert network("unknown") == "unknown"


def test_changing_the_address_within_an_ipv6_network_does_not_get_round_the_limit_a_minute(combined_client, monkeypatch):
    monkeypatch.setattr(auth_settings, "TRUST_X_FORWARDED_FOR", True)
    monkeypatch.setattr(auth_settings, "LOGIN_MAX_PER_MINUTE", 2)

    def sign_in_from(address):
        headers = {"X-Forwarded-For": f"1.2.3.4, {address}"}
        return combined_client.post("/api/auth/login", json={"role": "admin"}, headers=headers).status_code

    assert [sign_in_from(f"2001:db8:1:2::{n}") for n in (1, 2, 3)] == [200, 200, 429]
    assert sign_in_from("2001:db8:1:3::1") == 200


def test_addresses_are_not_stored():
    async def run():
        store = MemoryStore("unused")
        await accounts(store).ask(MINE, "9.9.9.9")
        assert "9.9.9" not in str(store._data)
        other = MemoryStore("unused")
        await accounts(other).ask(MINE, "9.9.9.9")  # Another salt
        assert (await store.find_one(LIMITS, {}))["key"] != (await other.find_one(LIMITS, {}))["key"]
    asyncio.run(run())


class Slow(MemoryStore):
    """Lets other tasks run at every step, as a database does."""

    async def find_one(self, *args):
        await asyncio.sleep(0)
        found = await super().find_one(*args)
        await asyncio.sleep(0)
        return found


def test_questions_at_once_cannot_share_the_last_place():
    async def run():
        store, clock = Slow("unused"), Clock()
        copies = [accounts(store, clock), accounts(store, clock)]  # Two copies of the app share no lock
        answers = await asyncio.gather(*(copies[n % 2].ask(MINE, "9.9.9.9") for n in range(12)))
        assert all(a.usage for a in answers) and sum(a.allowed for a in answers) == 3
        assert (await store.find_one(LIMITS, {}))["step"] == 1
    asyncio.run(run())


@pytest.mark.parametrize("how", ["fails", "hangs"])
def test_a_store_that_does_not_answer_lets_questions_through(how, caplog):
    class Broken(MemoryStore):
        async def find_one(self, *args):
            if how == "hangs":
                await asyncio.sleep(60)
            raise RuntimeError("secret address")

    async def run():
        counted = accounts(Broken("unused"), timeout=0.05)
        assert await counted.ask(MINE, "9.9.9.9") == (True, None)
        assert await counted.usage(MINE, "9.9.9.9") is None
    asyncio.run(run())
    assert "can't be checked" in caplog.text and "secret" not in caplog.text


def test_old_records_go_but_never_a_blocked_one():
    async def run():
        store, clock = MemoryStore("unused"), Clock()
        counted = accounts(store, clock, keep=2)
        for _ in range(4):
            await counted.ask(MINE, "1.1.1.1")
        for n in range(2, 7):
            clock.now += 1
            await counted.ask(MINE, f"1.1.1.{n}")
        assert await store.count(LIMITS) == 3
        assert len(await counted.stopped()) == 1
    asyncio.run(run())


# Through the API

@pytest.fixture
def limited(target, monkeypatch):
    """Three questions an hour, and `target.clock` for the time."""
    monkeypatch.setattr(settings, "CHAT_MAX_PER_HOUR", 3)
    monkeypatch.setattr(settings, "CHAT_WARN_AT", 2)
    target.clock = Clock()
    monkeypatch.setattr("features.limits.accounts.now", target.clock)
    return target


def test_the_chat_counts_blocks_and_goes_on(limited):
    limited.sign_in(MINE.mrn)
    assert limited.db("/limits/me").json()["usage"]["used"] == 0
    for n in (1, 2, 3):
        answer = limited.ask(patient_mrn=None)
        assert answer.status_code == 200 and answer.json()["usage"]["used"] == n
    assert limited.db("/limits/me").json()["usage"] == answer.json()["usage"]
    assert answer.json()["usage"]["warn_at"] == 2 and answer.json()["usage"]["resets_in"] == HOUR

    refused = limited.ask(patient_mrn=None)
    detail = refused.json()["detail"]
    assert refused.status_code == 429 and refused.headers["retry-after"] == str(HOUR)
    assert detail["error"] == "You've reached the limit of 3 questions an hour. You can ask again in 1 hour. In an emergency, call 911."
    assert detail["usage"]["state"] == "blocked" and detail["usage"] == limited.db("/limits/me").json()["usage"]

    limited.clock.now += HOUR
    assert limited.ask(patient_mrn=None).status_code == 200


def test_refused_requests_do_not_count(limited):
    limited.sign_in(MINE.mrn)
    for body in ({"patient_mrn": "P000123"}, {"llm_mode": "mock"}, {"query": "x" * 2001}):
        assert limited.ask(**{"patient_mrn": None, **body}).status_code in (403, 422)
    assert limited.db("/limits/me").json()["usage"]["used"] == 0


def test_an_admin_reviews_and_unblocks(limited, monkeypatch):
    monkeypatch.setattr(settings, "CHAT_BLOCK_HOURS", "1")
    limited.sign_in(MINE.mrn)
    for _ in range(4):
        limited.ask(patient_mrn=None)
    for path in ("/limits/accounts", "/limits/accounts/x/unblock"):
        assert (limited.db if path.endswith("accounts") else limited.send)(path).status_code == 403

    limited.sign_in()
    [blocked] = limited.db("/limits/accounts").json()["items"]
    assert blocked["account"] == {"role": "patient", "mrn": "MRN1001", "name": blocked["account"]["name"]}
    assert blocked["account"]["name"] and len(blocked["visitor"]) == 6
    assert (blocked["state"], blocked["offense"], blocked["blocked_for"]) == ("blocked", 1, HOUR)
    assert blocked["reason"] == "Asked more than 3 questions in an hour" and blocked["since"].endswith("Z")
    assert limited.ask().status_code == 200  # The admin has a limit of their own

    limited.clock.now += HOUR
    assert limited.db("/limits/accounts").json()["items"] == []
    limited.sign_in(MINE.mrn)
    for _ in range(4):
        answer = limited.ask(patient_mrn=None)
    assert "An admin has to review it" in answer.json()["detail"]["error"] and "retry-after" not in answer.headers

    limited.sign_in()
    [paused] = limited.db("/limits/accounts").json()["items"]
    assert (paused["state"], paused["blocked_until"]) == ("paused", None) and paused["reason"].endswith(", 2 times in a row")
    assert limited.send(f"/limits/accounts/{paused['id']}/unblock").status_code == 204
    assert limited.send(f"/limits/accounts/{paused['id']}/unblock").status_code == 404
    limited.sign_in(MINE.mrn)
    usage = limited.ask(patient_mrn=None).json()["usage"]
    assert (usage["used"], usage["offense"]) == (1, 0)


def test_without_a_limit_nothing_is_counted(target):
    assert settings.CHAT_MAX_PER_HOUR == 0 and file_values()["CHAT_MAX_PER_HOUR"] == 20
    assert target.ask().json()["usage"] is None
    assert target.db("/limits/me").json() == {"usage": None}


def test_only_the_chat_service_can_count_for_someone(db_client, combined_client):
    body = {"role": "patient", "mrn": "MRN1001", "address": "9.9.9.9"}
    assert db_client.post("/limits/questions", json=body).status_code == 403  # Signed in as the admin
    assert combined_client.post("/api/limits/questions", json=body).status_code == 403
    token = {"X-Service-Token": os.environ["SERVICE_TOKEN"]}
    assert db_client.post("/limits/questions", json=body, headers=token).json() == {"allowed": True, "usage": None}
    assert combined_client.post("/api/limits/questions", json=body, headers=token).status_code == 401


def test_a_faked_address_does_not_avoid_the_limit(combined_client, monkeypatch):
    monkeypatch.setattr(settings, "CHAT_MAX_PER_HOUR", 1)
    monkeypatch.setattr(chat_settings, "TRUST_X_FORWARDED_FOR", True)

    def ask(forwarded):
        body = {"patient_mrn": "P000123", "query": "Hi"}
        return combined_client.post("/api/triage", json=body, headers={"X-Forwarded-For": forwarded}).status_code

    assert [ask("1.1.1.1, 9.9.9.9"), ask("2.2.2.2, 9.9.9.9"), ask("2.2.2.2, 8.8.8.8")] == [200, 429, 200]


@pytest.mark.skipif("TEST_POSTGRES_URL" not in os.environ, reason="TEST_POSTGRES_URL is not set")
def test_a_block_outlasts_a_restart(tmp_path, monkeypatch):
    monkeypatch.setattr(agent_settings, "AGENTS_DATABASE_URL", os.environ["TEST_POSTGRES_URL"])
    monkeypatch.setattr(combined_settings, "FRONTEND_DIST", str(tmp_path))
    monkeypatch.setattr(settings, "CHAT_MAX_PER_HOUR", 1)
    monkeypatch.setattr(settings, "TRUST_X_FORWARDED_FOR", True)
    monkeypatch.setattr(chat_settings, "TRUST_X_FORWARDED_FOR", True)
    body = {"patient_mrn": "P000123", "query": "Hi"}
    new_here = {"X-Forwarded-For": f"visitor-{uuid.uuid4().hex}"}  # The database keeps what earlier runs of this test did

    def restarted():
        return TestClient(create_combined_app(), base_url="http://localhost", headers=new_here)

    with restarted() as client:
        sign_in(client, prefix="/api")
        assert [client.post("/api/triage", json=body).status_code for _ in range(2)] == [200, 429]
        blocked = client.get("/api/limits/accounts").json()["items"][0]
    with restarted() as client:
        sign_in(client, prefix="/api")
        assert client.get("/api/limits/me").json()["usage"]["state"] == "blocked"
        assert client.post("/api/triage", json=body).status_code == 429
        assert client.post(f"/api/limits/accounts/{blocked['id']}/unblock").status_code == 204
        assert client.post("/api/triage", json=body).status_code == 200
