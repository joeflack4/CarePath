"""The Guidelines page: what the app passes on to the guideline search, and what it refuses. The search is tests/fake_guidelines_service.py."""
import asyncio
import logging
from functools import partial

import httpx
import pytest
from fastapi import HTTPException

import features.guidelines as guidelines
from features.guidelines.client import FAILED, STARTING, GuideClient, access
from tests.fake_guidelines_service import KEY, create_app

URL = "http://localhost:9999"
CALLS = [("GET", "/search?q=cpap"), ("GET", "/documents"), ("GET", "/documents/ncd-240.4"), ("POST", "/ask"), ("POST", "/keys")]
QUESTION = {"question": "Does Medicare cover a CPAP machine?"}


def switch_on(monkeypatch, transport):
    monkeypatch.setattr(guidelines.settings, "GUIDE_SERVICE_URL", URL)
    monkeypatch.setattr(guidelines.settings, "GUIDE_APP_KEY", KEY)
    monkeypatch.setattr(guidelines, "GuideClient", partial(GuideClient, transport=transport))


@pytest.fixture
def service(monkeypatch):
    """Ask for this before `target`, so that the app starts with it."""
    fake = create_app()
    switch_on(monkeypatch, httpx.ASGITransport(fake))
    return fake


def call(target, method, path):
    if method == "GET":
        return target.db(f"/guidelines{path}")
    return target.send(f"/guidelines{path}", json=QUESTION if path == "/ask" else None)


def test_off_without_the_settings(target):
    assert target.db("/guidelines/status").json() == {"available": False}
    for method, path in CALLS:
        assert call(target, method, path).status_code == 404, path


@pytest.mark.parametrize("url, key", [
    ("", KEY), (URL, ""), (URL, "short"), ("http://guide.example.com", KEY), ("ftp://localhost", KEY), ("https://", KEY),
])
def test_settings_that_do_not_do(url, key, caplog):
    assert access(url, key) is None
    assert "isn't used" in caplog.text
    assert not any(value and value in caplog.text for value in (url, key))


@pytest.mark.parametrize("url", [URL, "https://guide.example.com/", "http://guide.carepath.svc.cluster.local:8000"])
def test_settings_that_do(url):
    assert access(url, KEY).url == url.rstrip("/")


@pytest.mark.parametrize("method, path", [("GET", "/status"), *CALLS])
def test_only_the_admin(service, target, method, path):
    target.sign_in("MRN1001")
    assert call(target, method, path).status_code == 403
    target.forget()
    assert call(target, method, path).status_code == 401
    assert not service.state.calls


def test_the_calls_of_the_contract(service, target):
    assert target.db("/guidelines/status").json() == {"available": True}
    assert not service.state.calls  # Asking whether there is a search doesn't wake it
    answer = call(target, "POST", "/ask").json()
    assert answer["answered"] and answer["sentences"][0]["passages"] == [1]
    passages = target.db("/guidelines/search?q=cancer&collection=guideline&limit=2").json()["passages"]
    assert passages and {p["collection"] for p in passages} == {"guideline"}
    assert target.db("/guidelines/documents").json()["counts"]["documents"] == 3
    assert target.db("/guidelines/documents/ncd-240.4").json()["sections"]
    missing = target.db("/guidelines/documents/ncd-0")
    assert (missing.status_code, missing.json()) == (404, {"detail": "There is no such document."})
    assert call(target, "POST", "/keys").json()["url"].endswith("/mcp")
    assert [path for _, path, *_ in service.state.calls] == [
        "/v1/ask", "/v1/search", "/v1/documents", "/v1/documents/ncd-240.4", "/v1/documents/ncd-0", "/v1/keys"]
    assert service.state.calls[1][3] == {"q": "cancer", "collection": "guideline", "limit": "2"}


def test_our_own_headers_only(service, target):
    mine = {"X-Visitor": "b" * 64, "X-Extra": "no"}
    target.browser.get(f"{target.prefix}/guidelines/documents", headers=mine)
    headers = service.state.calls[-1][2]
    assert headers["authorization"] == f"Bearer {KEY}"
    assert len(headers["x-visitor"]) == 64 and headers["x-visitor"] != mine["X-Visitor"]
    assert not {"cookie", "x-extra"} & set(headers)
    target.db("/guidelines/documents")
    assert service.state.calls[-1][2]["x-visitor"] == headers["x-visitor"]  # The same visitor, the same hash


@pytest.mark.parametrize("path", [
    "/search", "/search?q=ab", "/search?q=%20%20%20%20", f"/search?q={'a' * 501}", "/search?q=cpap&collection=other",
    "/search?q=cpap&limit=0", "/search?q=cpap&limit=11", "/documents/..", "/documents/%2E%2E", "/documents/..%2Fkeys",
    "/documents/a%3Fb", f"/documents/{'a' * 201}",
])
def test_searches_and_ids_that_are_not_passed_on(service, target, path):
    assert target.db(f"/guidelines{path}").status_code in (404, 422)
    assert not service.state.calls


@pytest.mark.parametrize("body", [{}, {"question": "ab"}, {"question": "   a   "}, {"question": "a" * 501}, {"question": 5}])
def test_questions_that_are_not_passed_on(service, target, body):
    assert target.send("/guidelines/ask", json=body).status_code == 422
    assert not service.state.calls


@pytest.fixture
def replies(monkeypatch):
    """A service that answers as the test says: set ["handler"]. Ask for this before `target`."""
    box = {}
    switch_on(monkeypatch, httpx.MockTransport(lambda request: box["handler"](request)))
    return box


@pytest.mark.parametrize("status, body, expected, detail", [
    (429, {"detail": "You have asked a lot today."}, 429, "You have asked a lot today."),
    (422, {"detail": "Ask a longer question."}, 422, "Ask a longer question."),
    (401, {"detail": "Wrong key"}, 502, FAILED),
    (403, {"detail": "No"}, 502, FAILED),
    (500, {"detail": "a traceback"}, 502, FAILED),
    (503, {"detail": "the database"}, 503, FAILED),
    (422, {"detail": [{"loc": ["body"]}]}, 502, FAILED),
    (200, None, 502, FAILED),
])
def test_errors(replies, target, status, body, expected, detail):
    replies["handler"] = lambda _: httpx.Response(status, json=body) if body else httpx.Response(status, text="<html>")
    answer = call(target, "POST", "/ask")
    assert (answer.status_code, answer.json()) == (expected, {"detail": detail})


@pytest.mark.parametrize("error, expected, detail", [(httpx.ReadTimeout, 503, STARTING), (httpx.ConnectError, 502, FAILED)])
def test_no_answer(replies, target, caplog, error, expected, detail):
    def handler(sent):
        raise error(f"failed for {sent.headers['authorization']}", request=sent)

    replies["handler"] = handler
    answer = call(target, "POST", "/ask")
    assert (answer.status_code, answer.json()) == (expected, {"detail": detail})
    assert KEY not in caplog.text


def test_the_key_is_in_no_answer_and_no_log(service, target, caplog):
    caplog.set_level(logging.DEBUG)
    said = "".join(call(target, method, path).text for method, path in [("GET", "/status"), *CALLS])
    assert service.state.calls and KEY not in said + caplog.text


def ask_once(handler, url="https://guide-abc.run.app", timeout=60):
    async def go():
        client = GuideClient(access(url, KEY), timeout, httpx.MockTransport(handler))
        try:
            return await client.ask("POST", "/v1/ask", "a" * 64, body=QUESTION)
        finally:
            await client.close()

    return asyncio.run(go())


@pytest.mark.parametrize("status", [429, 500])
def test_a_refusal_by_cloud_run_is_sent_again(monkeypatch, status):
    monkeypatch.setattr("features.guidelines.client.RETRY_SECONDS", 0)
    answers = [httpx.Response(status, html="<h1>Rate exceeded</h1>"), httpx.Response(200, json={"ok": True})]
    assert ask_once(lambda _: answers.pop(0)) == {"ok": True} and not answers


@pytest.mark.parametrize("url, response", [
    ("https://guide-abc.run.app", httpx.Response(429, json={"detail": "The day's limit."})),  # The service's own
    (URL, httpx.Response(500, html="<h1>Error</h1>")),  # Not on Cloud Run
])
def test_other_refusals_are_not_sent_again(url, response):
    sent = []
    with pytest.raises(HTTPException):
        ask_once(lambda request: sent.append(request) or response, url)
    assert len(sent) == 1


def test_a_first_call_may_take_longer():
    """60 s for the first call, which may find the service asleep, and 50 s once it's awake."""
    async def go():
        limits = []

        def handler(request):
            limits.append(request.extensions["timeout"]["read"])
            return httpx.Response(200, json={})

        client = GuideClient(access(URL, KEY), 60, httpx.MockTransport(handler))
        await client.ask("POST", "/v1/ask", "a" * 64)
        await client.ask("POST", "/v1/ask", "a" * 64)
        await client.close()
        return limits

    first, second = asyncio.run(go())
    assert 59 < first <= 60 and 49 < second <= 50


def test_a_new_cookie_is_no_new_visitor(service, target):
    seen = set()
    for cookie in ("one", "two"):
        target.browser.cookies.set("carepath_visitor", cookie)
        target.db("/guidelines/documents")
        seen.add(service.state.calls[-1][2]["x-visitor"])
    assert len(seen) == 1 and "testclient" not in seen.pop()
