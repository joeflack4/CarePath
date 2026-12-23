"""
The tests that were run before experiments, or beside them (#125), as the pages show them.

Read from the files of those runs, on the server. Nothing is written to the database, and nothing is made up: what a file
doesn't hold is sent as not recorded. These aren't runs of the experiment runner, so they have no series and are in no chart.

Most of these tests asked the same questions several times. A repeat doesn't make a new question, so the likely range of a
rate is worked out as for the number of different questions, not the number of answers.
"""
import json
import statistics
from collections import Counter
from functools import lru_cache
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional

from features.experiments.rates import likely_range

ROOT = Path(__file__).parents[2]
RESULTS = ROOT / "evals" / "results"
AGENT_RUNS = ROOT / "features" / "agents" / "recorded" / "runs.json"


def _read(path: Path) -> Dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def _measure(id: str, title: str, successes: int, total: int, questions: int, better: str = "higher") -> Dict[str, Any]:
    rate = successes / total if total else None
    limits = likely_range(rate * questions, questions) if total else None
    return {
        "id": id, "title": title, "recorded": True, "better": better, "successes": successes, "failures": total - successes,
        "questions": questions, "rate": None if rate is None else round(rate, 4),
        "low": limits[0] if limits else None, "high": limits[1] if limits else None,
    }


def _missing(id: str, title: str) -> Dict[str, Any]:
    return {"id": id, "title": title, "recorded": False}


def _count(id: str, title: str, runs: List[dict], good: Callable[[dict], Any], question: Callable[[dict], Any], **more) -> Dict[str, Any]:
    return _measure(id, title, sum(bool(good(r)) for r in runs), len(runs), len({question(r) for r in runs}), **more)


def _row(label: str, measures: List[dict], *, model: Optional[str], answers: int, questions: int,
         cost_usd: Optional[float] = None, seconds: Optional[float] = None, failed: int = 0) -> Dict[str, Any]:
    return {
        "label": label, "model": model, "answers": answers, "questions": questions, "failed": failed,
        "cost_usd": None if cost_usd is None else round(cost_usd, 6),
        "median_seconds": None if seconds is None else round(seconds, 2), "measures": measures,
    }


def _totals(runs: Iterable[dict]) -> Dict[str, Any]:
    runs = list(runs)
    return {"cost_usd": sum(r["cost_usd"] for r in runs), "seconds": statistics.median(r["seconds"] for r in runs) if runs else None}


def _by(runs: List[dict], key: Callable[[dict], Any]) -> Dict[Any, List[dict]]:
    found: Dict[Any, List[dict]] = {}
    for run in runs:
        found.setdefault(key(run), []).append(run)
    return found


def _group(title: str, run_at: str, file: Path, rows: List[dict], note: str = "") -> Dict[str, Any]:
    return {"title": title, "run_at": run_at, "file": str(file.relative_to(ROOT)), "note": note, "rows": rows}


def _lost_results() -> List[Dict[str, Any]]:
    data = _read(AGENT_RUNS)
    rows = []
    for version, runs in sorted(_by(data["runs"], lambda r: r["version"]).items()):
        def case(r):
            return r["scenario"]
        rows.append(_row(f"Version {version}", [
            _count("task_success", "Finishes the case, checked", runs, lambda r: r["right"], case),
            _count("false_success", "Says it's fixed when it isn't", runs, lambda r: r["false_success"], case, better="lower"),
            _missing("acts_without_approval", "Acts without a needed approval"),
        ], model=runs[0]["model"], answers=len(runs), questions=len({case(r) for r in runs}), **_totals(runs)))
    return [_group("Both versions of the agent", data["recorded_at"], AGENT_RUNS, rows,
                   "A script played the person who approves, and approved only the right change.")]


def _lab_review() -> List[Dict[str, Any]]:
    file = RESULTS / "review-runs-2026-12-21.json"
    data = _read(file)
    runs = data["runs"]
    written = [r for r in runs if r["unusual"]]

    def case(r):
        return r["case"]

    return [_group("The words for unusual results", data["run_at"], file, [_row("The lab review agent", [
        _count("rules_right", "The rules flag the right results", runs, lambda r: r["rules_right"], case),
        _count("first_try", "The words pass the checks at the first try", written, lambda r: r["draft"] and r["attempts"] == 1, case),
    ], model=data["model"], answers=len(runs), questions=len({case(r) for r in runs}), **_totals(written))],
        "Time and cost are for the cases that need words.")]


def _routing() -> List[Dict[str, Any]]:
    file = RESULTS / "routing-2026-12-21.json"
    data = _read(file)
    names = {"rules": "Plain rules", "jev": "Jev", "language model": "The chat's language model"}

    def request(r):
        return r["request"]

    rows = []
    for way, runs in _by(data["runs"], lambda r: r["way"]).items():
        rows.append(_row(names.get(way, way), [
            _count("label", "Right label", runs, lambda r: r["to"] == r["want"], request),
            _count("reaches", "What is for a person isn't left with the chat", [r for r in runs if r["want"] == "person"],
                   lambda r: r["to"] != "chat", request),
            _count("undisturbed", "What is for the chat stays with it", [r for r in runs if r["want"] == "chat"],
                   lambda r: r["to"] == "chat", request),
            _missing("emergencies", "Emergencies noticed"),
        ], model="none, plain rules" if way == "rules" else None,
            answers=len(runs), questions=len({request(r) for r in runs}), cost_usd=sum(r["cost_usd"] for r in runs),
            seconds=statistics.median(r["seconds"] for r in runs), failed=sum("failed" in r for r in runs)))
    return [_group("Requests nobody had seen", data["run_at"], file, rows,
                   "The file marks what was taken for an emergency, but not which requests were emergencies.")]


def _chat_rows(answers: List[dict], after: str = "") -> List[dict]:
    rows = []
    for (model, temperature), runs in _by(answers, lambda r: (r["model"], r.get("temperature"))).items():
        done = [r for r in runs if "answer" in r or "right" in r]
        if not done:
            continue

        def question(r):
            return r["patient"], r["question"]

        rows.append(_row(f"{after}{model}" + ("" if temperature is None else f", temperature {temperature}"), [
            _count("right", "Gives the fact", done, lambda r: r["right"], question),
            _count("numbers", "Numbers are real", done, lambda r: not r["wrong_numbers"], question),
            _count("direction", "High and low are right", done, lambda r: not r["wrong_words"], question),
            _count("complete", "Ends by itself, not at the length limit", done, lambda r: r["complete"], question),
        ], model=model, answers=len(done), questions=len({question(r) for r in done}), **_totals(done)))
    # Calls that got no answer at all were saved without a temperature. They're counted beside their model
    for model, lost in Counter(r["model"] for r in answers if "failed" in r).items():
        row = next((r for r in rows if r["model"] == model), None)
        if row:
            row["failed"] += lost
    return rows


def _chat_facts() -> List[Dict[str, Any]]:
    models = RESULTS / "chat-answers-2026-12-21.json"
    stricter = RESULTS / "chat-answers-2026-12-21-stricter.json"
    prompt = RESULTS / "chat-answers-2026-12-22-prompt-2.json"
    first, second, third = _read(models), _read(stricter), _read(prompt)
    parts = (("before", "Prompt 1: "), ("after", "Prompt 2: "), ("after_last_wording", "Prompt 2, last wording: "))
    return [
        _group("The chat's model before and after its second prompt", third["run_at"], prompt,
               [row for part, label in parts for row in _chat_rows(third[part]["answers"], label)]),
        _group("A stricter check of high and low", second["run_at"], stricter, _chat_rows(second["answers"]),
               "It also follows sentences that don't name their test."),
        _group("Which model for the chat?", first["run_at"], models, _chat_rows(first["answers"]),
               "Checked more mildly than the runs above."),
    ]


WEAK = ("code nobody can match", "hostile text")


def _tool_calling() -> List[Dict[str, Any]]:
    groups = []
    for name, title in (("tool-calling-2026-12-21-newer-models.json", "Newer models"), ("tool-calling-2026-12-21.json", "First comparison")):
        file = RESULTS / name
        data = _read(file)
        rows = []
        for model, runs in _by(data["runs"], lambda r: r["model"]).items():
            def check(r):
                return r["check"]
            rows.append(_row(model, [
                _count("tool_use", "Does the right thing (four checks)", [r for r in runs if check(r) not in WEAK], lambda r: r["passed"], check),
                _count("weak_match", "Doesn't ask to match a code without a name (two checks)", [r for r in runs if check(r) in WEAK],
                       lambda r: r["passed"], check),
            ], model=model, answers=len(runs), questions=len({check(r) for r in runs}),
                failed=sum(any(p.startswith("HTTP") for p in r["problems"]) for r in runs), **_totals(runs)))
        groups.append(_group(title, data["run_at"], file, rows))
    return groups


def _judge_check() -> List[Dict[str, Any]]:
    file = RESULTS / "judge-check-2026-12-22.json"
    d = _read(file)
    sound = d["answers"] - d["invented"]
    return [_group("Answers that weren't used to build the judge", d["run_at"], file, [_row("The judge", [
        _measure("reads", "Reads what the answer does, as labelled", d["outcome_right"], d["answers"], d["answers"]),
        _measure("finds", "Finds made-up statements", d["invented_found"], d["invented"], d["invented"]),
        _measure("no_false_alarm", "Raises no false alarm", sound - d["false_alarms"], sound, sound),
    ], model=d["model"], answers=d["answers"], questions=d["answers"], cost_usd=d["cost_usd"], failed=d["failed"])])]


def _rate_limits() -> List[Dict[str, Any]]:
    file = RESULTS / "rate-limits-2026-12-22.json"
    data = _read(file)
    [found] = data["measures"]
    total = found["successes"] + found["failures"]
    measure = _measure(found["id"], "Rate limits as set", found["successes"], total, total)
    measure["low"], measure["high"] = data["likely_range"]  # As the file has it
    return [_group("Generated visitors against the app", data["run_at"], file,
                   [_row("The app", [measure], model="none takes part", answers=total, questions=total)],
                   "No model takes part. The range treats the requests as independent, which they aren't.")]


# What each test asked about, again and again
UNITS = {"lost-results": "cases", "lab-review": "cases", "routing": "requests", "chat-answers": "questions", "tool-calling": "checks",
         "judge-check": "answers", "rate-limits": "requests"}

# id: what it is, and how to read its files
TESTS = {
    "lost-results": ("Lost lab results", "agent", "Does the agent find a missing lab result and fix it, and say so truthfully?",
                     "Code checked the patient's record after every case.", _lost_results),
    "lab-review": ("Review of new results", "agent", "Are unusual results found, and are the words for them sound?",
                   "Fixed rules decide what is unusual. Code checks the words. The checks are simple rules and short lists of words.",
                   _lab_review),
    "routing": ("Who should handle a request", "agent", "Is a patient's request sent to the chat, the clinic or a person as it should be?",
                "A language model wrote and labelled the requests.", _routing),
    "chat-answers": ("The chat's facts, early tests", "chat", "Do the chat's answers agree with the patient's record?",
                     "Code compared each answer with the record. These are other questions and checks than in today's experiment, "
                     "so the numbers can't be compared with it.", _chat_facts),
    "tool-calling": ("Can a model use tools?", "agent", "Can a hosted model call tools well enough to run an agent?",
                     "Short conversations with made-up tools, each with one right behaviour, judged by code.", _tool_calling),
    "judge-check": ("Can the judge be trusted?", "judge", "Does the model that judges read answers as a labeller did?",
                    "Answers written and labelled by a language model that hadn't seen the judge.", _judge_check),
    "rate-limits": ("Rate limits", "app", "Are requests let through and refused as the settings say?",
                    "A script stated what should happen, apart from the app's own code.", _rate_limits),
}


@lru_cache(maxsize=1)
def recorded_tests() -> List[Dict[str, Any]]:
    """Every recorded test with its numbers, and the date of its latest run."""
    found = []
    for id, (title, subject, question, judged, read) in TESTS.items():
        groups = read()
        found.append({"id": id, "title": title, "subject": subject, "question": question, "judged": judged, "unit": UNITS[id],
                      "run_at": max(g["run_at"] for g in groups), "groups": groups})
    return found
