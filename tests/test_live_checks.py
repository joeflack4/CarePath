"""The scripts that check the live site: scripts/live_check.py and scripts/check_providers.py."""
import importlib.util
from datetime import date
from pathlib import Path

import httpx
import pytest

from carepath_common.settings import file_values


def script(name):
    spec = importlib.util.spec_from_file_location(name, Path(__file__).parent.parent / "scripts" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


live_check, check_providers = script("live_check"), script("check_providers")


def app(monkeypatch, *answers):
    """A stand-in for the live site that gives these answers to the questions, in turn."""
    replies = iter(answers)

    def handler(request):
        return next(replies) if request.url.path.endswith("/triage") else httpx.Response(200, json={})

    client = httpx.Client
    monkeypatch.setattr(live_check.httpx, "Client",
                        lambda **options: client(transport=httpx.MockTransport(handler), **options))
    monkeypatch.setattr(live_check.time, "sleep", lambda _: None)


def check(monkeypatch, *arguments):
    monkeypatch.setattr("sys.argv", ["live_check.py", "http://app.test", *arguments])
    return live_check.main()


def good(mode="hosted"):
    return httpx.Response(200, json={"response": "Fine.", "llm_mode": mode})


def busy():
    return httpx.Response(503, json={"detail": {"error": "The assistant is busy and could not answer."}})


def test_an_answer_passes(monkeypatch, capsys):
    app(monkeypatch, good())
    assert check(monkeypatch) == 0 and "Answered" in capsys.readouterr().out


def test_one_busy_minute_does_not_fail_it(monkeypatch):
    app(monkeypatch, busy(), good())
    assert check(monkeypatch, "--tries", "2") == 0


def test_it_says_when_only_the_providers_are_down(monkeypatch, capsys):
    app(monkeypatch, busy(), busy())
    assert check(monkeypatch, "--tries", "2") == 1
    assert "no model provider answered" in capsys.readouterr().out


@pytest.mark.parametrize("answer", [httpx.Response(500), good("mock"), httpx.Response(200, json={"response": " "})])
def test_other_failures(monkeypatch, answer):
    app(monkeypatch, answer)
    assert check(monkeypatch) == 1


def test_a_dropped_provider_is_noticed():
    listed = [{"id": "m", "providers": [{"provider": "a", "status": "live"}, {"provider": "b", "status": "error"}]}]
    assert check_providers.missing(["m:a", "m:b", "m:c"], listed) == ["m:b", "m:c"]


def test_an_end_date_is_noticed(monkeypatch, capsys):
    models = [{"id": "m/one", "hugging_face_id": "M/One", "expiration_date": "2027-03-10"}, {"id": "m/two", "hugging_face_id": "M/Two", "expiration_date": None},
              {"id": "m/two:free", "hugging_face_id": "M/Two", "expiration_date": "2027-01-01"}, {"id": "x", "hugging_face_id": None, "expiration_date": "2027-01-01"}]
    monkeypatch.setattr(check_providers, "fetch", lambda url: models)

    def fails(wanted, day):
        return check_providers.check_end_dates(wanted, date.fromisoformat(day))
    assert not fails(["M/Two:a"], "2027-02-01") and "no end date" in capsys.readouterr().out
    assert not fails(["M/One:a", "M/One:b"], "2027-02-02") and capsys.readouterr().out.count("retired on 2027-03-10, in 36 days") == 1
    assert fails(["M/One:a"], "2027-02-01")  # A Monday
    assert fails(["M/One:a"], "2027-02-24") and fails(["M/One:a"], "2027-03-11")  # 14 days before, and after
    monkeypatch.setattr(check_providers, "fetch", lambda url: [{"other": "shape", "hugging_face_id": "M/One"}])
    assert not fails(["M/One:a"], "2027-02-24") and "can't be read" in capsys.readouterr().out
    monkeypatch.setattr(check_providers, "fetch", lambda url: None)
    assert not fails(["M/One:a"], "2027-02-24")


def test_the_named_providers_come_from_the_settings():
    names = check_providers.named()
    assert any(name.startswith(file_values()["SECOND_MODEL"].partition(":")[0]) for name in names)
    assert len(names) >= 2 and all(":" in name for name in names)
