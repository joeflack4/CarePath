"""The help assistant (docs/help-assistant.md): the pages it's sent, the requests it passes on, and who may make them."""
import time

import httpx
import pytest

from features import help as help_assistant
from features.help import pages
from features.help import service as help_service
from tests.fake_help_service import APP_KEY, PASS_KEY, FakeHelp

QUESTION = {"request_id": "one", "question": "How do I sign out?"}
ID = "q" * 32


@pytest.fixture
def fake(monkeypatch):
    """The service, set up for both deployments. Ask for it before `target`, which starts the apps."""
    fake = FakeHelp()
    monkeypatch.setattr(help_assistant, "HelpService", lambda url, key: help_service.HelpService(url, key, fake.transport))
    for name, value in (("URL", "https://help.test"), ("APP_KEY", APP_KEY), ("PASS_KEY", PASS_KEY)):
        monkeypatch.setattr(help_assistant.settings, f"AGENT_SERVICE_{name}", value)
    return fake


def until(true):
    deadline = time.time() + 5
    while not true():
        assert time.time() < deadline, "It didn't happen"
        time.sleep(0.01)


def put(target, path, body):
    return target.send(path, json=body)


# The pages that are sent

def test_the_guide_is_made_into_pages():
    documents = pages.documents()
    found = {page["slug"]: page for page in documents["pages"]}
    assert [page["slug"] for page in documents["pages"]][:4] == ["guide", "signing-in", "home", "chat"]
    assert "help" in found and found["guide"]["parent"] is None and found["chat"]["parent"] == "guide"
    assert found["chat"]["url"] == "/#help/chat" and found["chat"]["title"] == "Chat"
    assert documents["section_url"] == "/#help/{slug}/{anchor}" and documents["image_url"] == "/api/help/media/{name}"
    everything = "\n".join(page["markdown"] for page in documents["pages"])
    for gone in ("<img", "<details>", "<summary>", "[User guide](README.md) ·", "../media/", "](README.md"):
        assert gone not in everything
    assert pages.documents()["revision"] == documents["revision"]


def test_links_and_pictures_are_rewritten(tmp_path):
    (tmp_path / "README.md").write_text("# Guide\n\n1. [B](b.md): the second\n2. [A](a.md): the first\n")
    (tmp_path / "a.md").write_text("# A\n")
    (tmp_path / "b.md").write_text(
        "# B\n\n[User guide](README.md) · Next: [A](a.md)\n\n<details>\n<summary>Video</summary>\n\n"
        "![It moves](../media/user-guide/x-video.gif)\n\n</details>\n\n"
        '<img src="../media/user-guide/x.png" alt="Don&#39;t" width="500">\n\n![One](../media/user-guide/y.png)\n\n'
        "[start](README.md#start) [here](#here) [design](../design-access.md#does-it-leak) [out](https://example.com/a.md)\n")
    found = pages.read_pages(tmp_path)
    assert [(page["slug"], page["position"]) for page in found] == [("guide", 0), ("b", 1), ("a", 2)]
    assert found[1]["markdown"] == (
        "# B\n\n[Video: It moves](https://github.com/joeflack4/CarePath/blob/main/docs/media/user-guide/x-video.gif)\n\n"
        "![Don't](x.png)\n\n![One](y.png)\n\n"
        "[start](guide.md#start) [here](#here) [design](https://github.com/joeflack4/CarePath/blob/main/docs/design-access.md#does-it-leak) "
        "[out](https://example.com/a.md)\n")
    assert pages.documents(tmp_path / "nothing") is None  # Never an empty set, which would remove every page


def test_the_images_hold_what_is_needed():
    size = sum(path.stat().st_size for path in pages.pictures().values())
    assert 0 < size < 15_000_000
    for name in ("Dockerfile", ".dockerignore", ".gcloudignore", ".github/workflows/deploy.yml"):
        assert "docs/user-guide" in (pages.ROOT / name).read_text(), name


# Sync

def test_the_guide_is_sent_at_the_start_and_only_when_it_changed(fake, target):
    until(lambda: fake.calls("PUT", "/docs"))
    time.sleep(0.05)
    sent = fake.calls("PUT", "/docs")[0][2]
    assert sent == pages.documents() and fake.docs["revision"] == sent["revision"]
    count = len(fake.calls("PUT", "/docs"))
    for _ in range(3):
        assert target.db("/help/config").json()["enabled"] is True
    assert len(fake.calls("PUT", "/docs")) == count


def test_a_failed_send_is_tried_again_with_a_later_request(fake, monkeypatch, request):
    monkeypatch.setattr(help_service, "RETRY_SECONDS", 0)
    fake.troubles = [httpx.ConnectError("asleep")]
    client = request.getfixturevalue("combined_client")
    until(lambda: fake.asked)
    time.sleep(0.05)
    assert not fake.calls("PUT", "/docs")
    client.get("/api/help/articles")
    until(lambda: fake.calls("PUT", "/docs"))


# Off

@pytest.mark.parametrize("path", [
    "/help/static/widget.js", "/help/media/signing-in-full.png", "/help/search?q=x", "/help/articles", "/help/articles/chat",
    f"/help/questions/{ID}", "/help/report",
])
def test_without_the_service_there_is_no_help(target, path):
    assert target.db("/help/config").json() == {"enabled": False}
    assert target.db(path).status_code == 404
    assert put(target, "/help/questions", QUESTION).status_code == 404


@pytest.fixture
def without_help(fake):
    fake.part = False
    return fake


def test_a_service_without_the_help_part(without_help, target):
    assert target.db("/help/config").json() == {"enabled": False}
    assert target.db("/help/static/widget.js").status_code == 404
    assert target.db("/help/articles").status_code == 404
    assert not without_help.calls("PUT", "/docs")


# Passing requests on

def test_requests_are_passed_on_as_the_contract_has_them(fake, target):
    config = target.db("/help/config").json()
    assert config["enabled"] is True and config["greeting"] == "Hi"
    for _ in range(2):
        script = target.db("/help/static/widget.js")
        assert script.status_code == 200 and script.headers["content-type"].startswith("text/javascript")
    assert len(fake.calls("GET", "/static/widget.js")) == 1  # Kept in memory
    assert target.db("/help/static/secrets.js").status_code == 404
    assert target.db("/help/media/signing-in-full.png").headers["content-type"] == "image/png"
    assert target.db("/help/media/signing-in-patient-video.gif").status_code == 404
    assert target.db("/help/media/..%2F..%2Fconfig.yaml").status_code == 404
    assert target.db("/help/articles/chat").json() == {"path": "/articles/chat"}
    assert target.db("/help/search?q=sign+out").status_code == 200
    assert fake.calls("GET", "/search")[0][3] == {"q": "sign out", "limit": "6", "mode": "both"}


def test_the_user_id_is_made_here(fake, target):
    target.sign_in("MRN1001")
    body = {**QUESTION, "user_id": "somebody else", "history": [{"role": "user", "content": "a"}, {"role": "assistant", "content": "b"}]}
    assert put(target, "/help/questions", body).status_code == 200
    _, _, sent, params, header = fake.calls("POST", "/questions")[0]
    assert sent["user_id"] == header != "somebody else" and len(header) == 40
    assert sent["request_id"] != "one" and sent["kind"] == "answer" and params == {"wait": "25"}
    target.db(f"/help/questions/{ID}")
    put(target, f"/help/questions/{ID}/rating", {"helpful": True})
    assert fake.calls("GET", f"/questions/{ID}")[0][4] == header
    assert fake.calls("POST", f"/questions/{ID}/rating")[0][4] == header
    # Another account in the same browser is somebody else, and so are its request ids
    target.sign_in("MRN1002")
    put(target, "/help/questions", QUESTION)
    other = fake.calls("POST", "/questions")[1][2]
    assert other["user_id"] != header and other["request_id"] != sent["request_id"]


def test_staff_only(fake, target):
    decide, reply = f"/help/questions/{ID}/decision", {**QUESTION, "kind": "reply"}
    assert put(target, "/help/questions", reply).status_code == 200
    assert put(target, decide, {"decision": "used", "text": "Hello", "by": "a stranger"}).status_code == 200
    assert put(target, "/help/unanswered/close", {"ids": [ID], "by": "a stranger"}).status_code == 200
    assert target.db("/help/report?days=7").status_code == 200
    assert fake.calls("POST", f"/questions/{ID}/decision")[0][2] == {"decision": "used", "text": "Hello", "by": "admin"}
    assert fake.calls("POST", "/unanswered/close")[0][2] == {"ids": [ID], "by": "admin"}

    before = len(fake.asked)
    target.sign_in("MRN1001")
    for refused in (put(target, "/help/questions", reply), put(target, decide, {"decision": "used"}),
                    put(target, "/help/unanswered/close", {"ids": [ID]}), target.db("/help/report")):
        assert refused.status_code == 403
    target.forget()
    for refused in (put(target, "/help/questions", QUESTION), target.db("/help/config"), target.db("/help/static/widget.js"),
                    target.db("/help/media/signing-in-full.png"), target.db("/help/report"), target.db("/help/search?q=x")):
        assert refused.status_code == 401
    assert len(fake.asked) == before


@pytest.mark.parametrize("body", [
    {"request_id": "one"}, {**QUESTION, "question": "x" * 4001}, {**QUESTION, "kind": "poem"}, {**QUESTION, "history": [{"role": "user", "content": "a"}] * 9},
    {**QUESTION, "history": [{"role": "user", "content": "x" * 4001}]}, {**QUESTION, "history": [{"role": "system", "content": "a"}]},
])
def test_bodies_are_typed(fake, combined_client, body):
    assert combined_client.post("/api/help/questions", json=body).status_code == 422
    assert not fake.calls("POST", "/questions")


def test_ids_are_checked(fake, combined_client):
    assert combined_client.get("/api/help/articles/a.b").status_code == 422
    assert combined_client.post("/api/help/unanswered/close", json={"ids": ["../x"]}).status_code == 422


@pytest.mark.parametrize("trouble, status, words", [
    (500, 503, "busy"), (401, 503, "busy"), (429, 429, "Trouble 429"), (400, 400, "Trouble 400"), (httpx.ReadTimeout("slow"), 503, "busy"),
])
def test_the_service_in_trouble(fake, combined_client, trouble, status, words):
    combined_client.get("/api/help/config")
    until(lambda: fake.calls("PUT", "/docs"))
    fake.troubles = [trouble]
    answer = combined_client.get("/api/help/articles")
    assert answer.status_code == status and words in answer.json()["error"]
    assert answer.json()["error"] == answer.json()["detail"]


# Limits

def test_questions_and_searches_are_limited(fake, combined_client, monkeypatch):
    monkeypatch.setattr(help_assistant.settings, "HELP_MAX_PER_MINUTE", 2)
    monkeypatch.setattr(help_assistant.settings, "HELP_SEARCHES_PER_MINUTE", 1)
    statuses = [combined_client.post("/api/help/questions", json=QUESTION).status_code for _ in range(3)]
    assert statuses == [200, 200, 429] and len(fake.calls("POST", "/questions")) == 2
    assert [combined_client.get("/api/help/search?q=x").status_code for _ in range(2)] == [200, 429]


def test_a_day_has_a_limit_for_everyone(fake, combined_client, monkeypatch):
    monkeypatch.setattr(help_assistant.settings, "HELP_MAX_PER_DAY", 1)
    assert combined_client.post("/api/help/questions", json=QUESTION).status_code == 200
    refused = combined_client.post("/api/help/questions", json=QUESTION)
    assert refused.status_code == 429 and "daily limit" in refused.json()["error"]


def test_what_was_searched_for_is_not_logged():
    from carepath_common.log_privacy import clean

    assert clean('"GET /api/help/search?q=my+rash&limit=6 HTTP/1.1"') == '"GET /api/help/search?q=[hidden]&limit=6 HTTP/1.1"'
