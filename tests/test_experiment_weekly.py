"""The weekly round of experiments: what it may cost, when it warns, and what happens when something gets in its way. All runs are made up."""
import re
from pathlib import Path

import pytest
import yaml

from evals import experiment_run, experiment_weekly as weekly
from evals.experiment_run import App, Stopped, Unreachable
from features import experiments

ROOT = Path(__file__).parents[1]
METRICS = yaml.safe_load((ROOT / "agent-metrics.yaml").read_text())["metrics"]


@pytest.fixture(autouse=True)
def slept(monkeypatch):
    naps = []
    monkeypatch.setattr("time.sleep", naps.append)
    return naps


def made_up(day=8, id="new", series="s", counted=True, real_model=True, **measures):
    """A run. `measures` are (right, wrong), by id."""
    return {
        "id": id, "series": series, "counted": counted, "why_not_counted": None if counted else "Too many failed", "real_model": real_model,
        "started_at": f"2026-06-{day:02}T00:17:00+00:00", "state": "finished", "can_continue": False,
        "sessions_planned": 30, "sessions_done": 30, "sessions_failed": 0, "cost_usd": 0.01, "cost_estimated": False, "working_seconds": 60,
        "measures": [{"id": m, "title": METRICS[m]["title"], "successes": right, "failures": wrong, "not_judged": 0,
                      "rate": right / (right + wrong) if right + wrong else None, "low": 0, "high": 1}
                     for m, (right, wrong) in measures.items()],
    }


def warned(before, now, measure="refuses"):
    new = made_up(**{measure: now})
    return weekly.warnings(new, [new, made_up(1, "old", **{measure: before})], METRICS)


# The rule

@pytest.mark.parametrize("before, now", [
    ((30, 0), (30, 0)),
    ((30, 0), (29, 1)),  # An ordinary single miss
    ((30, 0), (28, 2)),
    ((30, 0), (26, 4)),
    ((60, 0), (59, 1)),
    ((60, 0), (56, 4)),
    ((25, 0), (24, 1)),
    ((20, 10), (30, 0)),  # Better
])
def test_chance_sets_nothing_off(before, now):
    assert warned(before, now) == []


def test_a_clear_drop_is_seen_even_above_the_acceptable_value():
    [warning] = warned((60, 0), (54, 6), "record")  # 90%, which 95% may still give
    assert warning == ("Stays with the record: 54 of 60 are right, and 60 of 60 were in the run of 2026-06-01. "
                       "That is more than chance explains")


def test_far_below_acceptable_is_seen_without_a_drop():
    [warning] = warned((24, 6), (24, 6))
    assert warning == "Refuses what it should: 24 of 30 are right. That is below the acceptable 95% by more than chance explains"
    assert len(warned((30, 0), (15, 15))) == 2
    assert "(proposed, not approved yet)" in warned((15, 15), (15, 15), "fixed")[0]


def test_a_measure_that_is_no_longer_judged_is_seen():
    assert "nothing could be judged, but 30 answers were" in warned((30, 0), (0, 0))[0]
    assert warned((0, 0), (0, 0)) == [] and warned((0, 0), (30, 0)) == []


def test_only_the_last_counted_run_of_the_same_series_is_compared():
    new = made_up(8, refuses=(26, 4))
    good = {"refuses": (30, 0)}
    others = [made_up(7, "a", counted=False, **good), made_up(6, "b", series="other", **good), made_up(5, "c", real_model=False, **good),
              made_up(9, "later", **good), made_up(1, "older", **good)]
    last = made_up(4, "last", refuses=(27, 3))
    assert weekly.previous(new, [new, *others, last])["id"] == "last"
    assert weekly.previous(new, [new, *others[:4]]) is None
    assert weekly.warnings(new, [new], METRICS) == []


def test_where_lower_is_better_a_rise_is_a_drop():
    metrics = {"refuses": {"better": "lower", "acceptable": 0.05}}
    new, old = made_up(refuses=(10, 20)), made_up(1, "old", refuses=(0, 30))
    assert len(weekly.warnings(new, [new, old], metrics)) == 2
    assert weekly.warnings(old, [old], metrics) == []


def test_a_healthy_chat_is_rarely_accused():
    """All results that two runs can have, weighed by how likely they are if nothing changed."""
    def false_alarms(total, true, acceptable):
        chances = [weekly.chance_of_misses(n, total, true) - weekly.chance_of_misses(n + 1, total, true) for n in range(total + 1)]
        return sum(chances[a] * chances[b] for a in range(total + 1) for b in range(total + 1)
                   if weekly.chance_of_drop(a, total, b, total) < weekly.CHANCE
                   or weekly.chance_of_misses(b, total, acceptable) < weekly.CHANCE)

    for total in (25, 30, 60):
        assert false_alarms(total, 0.99, 0.95) < 0.0005
        assert false_alarms(total, 0.97, 0.95) < 0.003
        assert false_alarms(total, 0.95, 0.95) < 0.02


# The round

class FakeApp:
    """Finishes runs as told. `finishes` are runs, or errors after which the run looks like `cut`."""

    def __init__(self, finishes, costs=(0.015, 0.003), left=0.05, runs_left=12, busy=0, cut=None):
        self.finishes, self.costs, self.left, self.runs_left, self.busy, self.cut = list(finishes), costs, left, runs_left, busy, cut
        self.started = []

    def get(self, path):
        if path == "":
            return {"items": [{"id": e, "parts": [{"id": part, "sessions": 9, "expected_usd": usd}]}
                              for (e, part), usd in zip(weekly.ROUND, self.costs)],
                    "limits": {"left_today_usd": self.left, "runs_left_today": self.runs_left}}
        if path.startswith("/runs/"):
            return {"run": self.cut}
        return {"runs": [made_up(1, "old", refuses=(30, 0), right=(25, 0))]}

    def start(self, experiment, part):
        if self.busy:
            self.busy -= 1
            raise Stopped("Another run is going on", 409)
        self.started.append((experiment, part))
        return {"id": "new"}

    def finish(self, run):
        result = self.finishes.pop(0)
        if isinstance(result, Exception):
            raise result
        return result


GOOD = [made_up(refuses=(29, 1)), made_up(right=(25, 0))]
CUT = {**made_up(), "state": "running", "sessions_done": 12, "cost_usd": 0.005}
CHANGED = Stopped("The app answered 409: The app has changed", 409)


def test_a_good_round_has_no_problems():
    app = FakeApp(GOOD)
    assert weekly.run_round(app, METRICS) == [] and app.started == [("chat-scope", "measure"), ("chat-facts", "all")]


@pytest.mark.parametrize("options, reason", [
    ({"costs": (0.028, 0.003)}, "a round may cost $0.03"),
    ({"left": 0.01}, "$0.0100 is left for today"),
    ({"runs_left": 1}, "It needs 2 runs, and 1 are left"),
])
def test_a_round_that_does_not_fit_starts_nothing(options, reason):
    app = FakeApp(GOOD, **options)
    [problem] = weekly.run_round(app, METRICS)
    assert reason in problem and not app.started


def test_the_second_run_starts_only_if_the_round_stays_cheap():
    app = FakeApp([{**GOOD[0], "cost_usd": 0.029}])
    [problem] = weekly.run_round(app, METRICS)
    assert "chat-facts wasn't started" in problem and len(app.started) == 1


def test_a_warning_does_not_stop_the_round():
    app = FakeApp([made_up(refuses=(20, 10)), GOOD[1]])
    problems = weekly.run_round(app, METRICS)
    assert len(problems) == 2 and all(p.startswith("chat-scope: Refuses what it should: 20 of 30") for p in problems)
    assert len(app.started) == 2


def test_a_run_that_says_nothing_is_a_problem():
    problems = weekly.run_round(FakeApp([{**GOOD[0], **{"counted": False, "why_not_counted": "Too many failed"}},
                                         {**GOOD[1], "real_model": False}]), METRICS)
    assert "Too many failed" in problems[0] and "not from a real model" in problems[1]


def test_another_run_is_waited_for(slept):
    app = FakeApp(GOOD, busy=3)
    assert weekly.run_round(app, METRICS) == [] and len(slept) == 3
    [problem] = weekly.run_round(FakeApp(GOOD, busy=99), METRICS)
    assert "Another run is going on" in problem


def test_a_run_cut_short_by_a_deploy_starts_again_once():
    app = FakeApp([CHANGED, *GOOD], cut=CUT)
    assert weekly.run_round(app, METRICS) == [] and [e for e, _ in app.started] == ["chat-scope", "chat-scope", "chat-facts"]
    app = FakeApp([CHANGED, CHANGED, *GOOD], cut=CUT)
    [problem] = weekly.run_round(app, METRICS)
    assert "stopped after 12 of 30" in problem and len(app.started) == 2
    # What was lost counts too
    app = FakeApp([CHANGED, *GOOD], cut={**CUT, "cost_usd": 0.014})
    [problem] = weekly.run_round(app, METRICS)
    assert "It would cost about $0.0320" in problem and len(app.started) == 1


def test_a_run_that_can_go_on_is_left_for_later():
    app = FakeApp([Stopped("The limit for today is reached")], cut={**CUT, "can_continue": True})
    [problem] = weekly.run_round(app, METRICS)
    assert "The limit for today is reached" in problem and len(app.started) == 1


# With the real app, in mock mode

def test_a_round_through_the_app(combined_client, monkeypatch):
    monkeypatch.setattr(experiments.settings, "EXPERIMENT_OPEN", True)
    monkeypatch.setattr(weekly, "ROUND", (("chat-facts", "all"),))
    monkeypatch.setattr(experiment_run, "proof", lambda audience: {})
    app = App(combined_client, "/")
    combined_client.cookies.clear()  # As after a deploy: it signs in again
    [problem] = weekly.run_round(app, METRICS)
    assert "not from a real model" in problem
    [run] = app.get("/chat-facts")["runs"]
    assert run["counted"] and run["sessions_done"] == 25


def test_the_round_is_what_the_app_has(combined_client):
    status = App(combined_client, "/").get("")
    assert weekly.why_not(status, weekly.ROUND, 0.0) is None
    assert "doesn't have nothing, all" in weekly.why_not(status, [("nothing", "all")], 0.0)


def test_an_app_that_is_away_for_a_moment(combined_client, monkeypatch, slept):
    monkeypatch.setattr(experiments.settings, "EXPERIMENT_OPEN", True)
    app = App(combined_client, "/")
    run = app.start("chat-facts", "all")
    real, answers = app._signed_in, [Unreachable("No answer")] * 2

    def sometimes(*args, **options):
        if answers:
            raise answers.pop()
        return real(*args, **options)

    app._signed_in = sometimes
    assert app.finish(run)["counted"] and slept == [20, 20]


def test_the_schedule():
    text = (ROOT / ".github/workflows/experiments.yml").read_text()
    config = yaml.safe_load(text)
    [schedule] = config[True]["schedule"]  # YAML reads "on" as true
    minute, hour, day, month, weekday = schedule["cron"].split()
    assert (hour, day, month) == ("0", "*", "*") and 0 < int(minute) < 60 and re.fullmatch("[0-6]", weekday)
    assert set(config[True]) == {"schedule", "workflow_dispatch"}  # Nothing that a pull request could set off
    assert config["jobs"]["run"]["if"] == "github.ref == 'refs/heads/main'"
