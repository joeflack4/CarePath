"""A small version of evals/rate_limits.py: the app does as the settings say, and a broken one is seen to."""
import json

import pytest

from carepath_common import limits
from carepath_common.limits import RateLimiter
from evals import rate_limits
from features.limits import policy

SMALL = [c for c in rate_limits.CONFIGS if c.name in ("small", "all three")]


def test_the_app_does_as_the_settings_say(tmp_path, monkeypatch, capsys):
    found = rate_limits.summary(rate_limits.run(1, SMALL), 1)
    [measure] = found["measures"]
    assert measure["failures"] == 0, measure["mistakes"]
    assert measure["successes"] > 500 and found["over_a_limit"]["successes"] > 100

    saved = tmp_path / "rate-limits.json"
    saved.write_text(json.dumps(found))
    from tests.test_agent_metrics import ROOT, checker
    monkeypatch.setattr("sys.argv", ["check_metrics.py", str(saved), "--repo", str(ROOT)])
    assert checker.main() == 0
    assert "| Rate limits as set | 100.0% |" in capsys.readouterr().out


def one_more_question(monkeypatch):
    real = policy.ask
    monkeypatch.setattr(policy, "ask", lambda record, rules, now: real(record, rules._replace(limit=rules.limit + 1), now))


def blocks_never_grow(monkeypatch):
    real = policy.ask
    monkeypatch.setattr(policy, "ask", lambda record, rules, now: real(
        record, rules._replace(blocks=rules.blocks[:1] * len(rules.blocks)), now))


def never_starting_over(monkeypatch):
    real = policy.current

    def current(record, now):
        return {**real(record, now), **{key: record[key] for key in ("step", "since", "blocked_until", "block_seconds")}}

    monkeypatch.setattr(policy, "current", current)


def asking_while_blocked_makes_it_longer(monkeypatch):
    real = policy.ask

    def ask(record, rules, now):
        after, allowed = real(record, rules, now)
        if policy.state(record, now) == "blocked":
            after["blocked_until"] += 60
        return after, allowed

    monkeypatch.setattr(policy, "ask", ask)


def one_more_a_minute(monkeypatch):
    real = RateLimiter.check
    monkeypatch.setattr(RateLimiter, "check", lambda self, client, per_minute, per_day: real(
        self, client, per_minute and per_minute + 1, per_day))


def each_ipv6_address_counts(monkeypatch):
    monkeypatch.setattr(limits, "network", lambda address: address)


def the_time_told_is_wrong(monkeypatch):
    real = policy.describe

    def describe(*args):
        usage = real(*args)
        return {**usage, "blocked_for": usage["blocked_for"] and usage["blocked_for"] + 60}

    monkeypatch.setattr(policy, "describe", describe)


@pytest.mark.parametrize("broken, story, kind", [
    (one_more_question, "bursts", "let through"),
    (blocks_never_grow, "repeat_offenses", "wrong time"),
    (never_starting_over, "calm_periods", "wrong time"),
    (asking_while_blocked_makes_it_longer, "repeat_offenses", "wrong time"),
    (one_more_a_minute, "minute_boundary", "let through"),
    (each_ipv6_address_counts, "minute_boundary", "let through"),
    (the_time_told_is_wrong, "block_boundaries", "wrong time"),
])
def test_a_broken_limit_lowers_the_rate(monkeypatch, broken, story, kind):
    broken(monkeypatch)
    found = rate_limits.summary(rate_limits.run(1, SMALL, only=[story]), 1)
    assert found["rate"] < 1 and found["measures"][0]["mistakes"][kind] > 0
