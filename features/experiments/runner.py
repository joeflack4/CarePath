"""
Runs experiments in small steps, each inside one request, because Cloud Run works only while it handles one.

Whoever started a run asks for its next step until it's finished (evals/experiment_run.py). Everything is saved
after each question, so a run that was cut short can go on, or stays as it is and is shown as incomplete.
"""
import asyncio
import logging
import time
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, NamedTuple, Optional, Sequence

from features.agents.model import Model
from features.experiments.base import Experiment, JudgeFailed, Question, fingerprint, questions_fingerprint
from features.experiments.budget import Budget, today
from features.experiments.chat import Answer, Chat, ChatFailed
from features.experiments.rates import MOST_FAILED, against, totals
from service_db_api.db.base import DataStore, DuplicateRecordError, Record

logger = logging.getLogger(__name__)

RUNS, SESSIONS, RECORDS = "experiment_runs", "experiment_sessions", "experiment_records"
TRIES = 3  # For one question, before it counts as failed
QUIET = timedelta(minutes=2)  # Without a step for this long, nobody is working on a run, or on one of its questions
OPEN_FOR = timedelta(days=2)  # A run can go on for this long after its start
RESERVE_USD = 0.001  # For one question. More than it can cost, even if several providers are tried
BIG = ("turns", "errors", "expected", "record")  # Fields of a session that a list doesn't need


class NotNow(Exception):
    """The run can't start or go on. The message is fit to show."""

    def __init__(self, message: str, over_limit: bool = False):
        super().__init__(message)
        self.over_limit = over_limit


class Limits(NamedTuple):
    sessions: int = 200  # For one run
    at_once: int = 4  # For one step
    keep_runs: int = 300


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _age(iso: str) -> timedelta:
    return _now() - datetime.fromisoformat(iso)


class Runner:
    def __init__(self, store: DataStore, chat: Optional[Chat], experiments: Sequence[Experiment], budget: Budget,
                 limits: Limits = Limits(), app_version: str = "local", live: bool = False,
                 judge_model: Optional[Model] = None):
        self.store, self.chat, self.budget, self.limits = store, chat, budget, limits
        self.experiments = {experiment.id: experiment for experiment in experiments}
        self._app_version, self._live, self._judge_model = app_version, live, judge_model

    # What is there

    def why_not(self) -> Optional[str]:
        """Why no run can start here, apart from the limits. None if one can."""
        if not self.chat:
            return "Runs aren't possible here, because the chat is a separate service"
        if self.chat.costs_money and self.store.name == "memory":  # Nor would the daily limit survive a restart
            return "The database can't be reached, and without it the results would be lost"
        return None

    def _versions(self, experiment: Experiment, part_id: str) -> Dict[str, Any]:
        return {
            "app": self._app_version, **self.chat.versions(),
            "questions": experiment.questions_version, "questions_fingerprint": questions_fingerprint(experiment.part(part_id)),
            "judge": experiment.judge_version,
        }

    def _why_over(self, run: Record) -> Optional[str]:
        """Why an unfinished run can't go on. None if it can."""
        if why := self.why_not():
            return why
        experiment = self.experiments.get(run["experiment"])
        if not experiment or not experiment.part(run["part"]) or self._versions(experiment, run["part"]) != run["versions"]:
            return "The app has changed since this run began, so its answers wouldn't belong together. Please start a new one."
        if _age(run["started_at"]) > OPEN_FOR:
            return "This run began too long ago. Please start a new one."
        return None

    def view(self, run: Record) -> Dict[str, Any]:
        """A run as the page gets it."""
        shown = {k: v for k, v in run.items() if k not in ("_id", "revision")}
        if run["state"] == "running" and _age(run["updated_at"]) > QUIET:
            shown["state"] = "incomplete"
        why_not_counted = None
        if run["state"] != "finished":
            why_not_counted = "It isn't finished"
        elif run["sessions_failed"] > MOST_FAILED * run["sessions_planned"]:
            why_not_counted = f"{run['sessions_failed']} of {run['sessions_planned']} questions got no answer that could be judged"
        why_over = self._why_over(run) if run["state"] == "running" else "It's finished"
        versions = run["versions"]
        # Targets aren't saved with a run: today's are what every run is compared with
        experiment = self.experiments.get(run["experiment"])
        targets = {m.id: m for m in experiment.measures if m.target} if experiment else {}
        shown["measures"] = [{**m, "target": targets[m["id"]].describe()["target"],
                              "target_result": against(targets[m["id"]].target.rate, m) if why_not_counted is None and run["purpose"] == "measure" else None}
                             if m["id"] in targets else m for m in run["measures"]]
        return {
            **shown, "counted": why_not_counted is None, "why_not_counted": why_not_counted,
            "can_continue": why_over is None, "why_not_continue": why_over,
            # Runs may be compared, and joined by a line in a chart, only if this is the same
            "series": f"{run['experiment']}/{run['part']}/questions-{versions['questions']}-{versions['questions_fingerprint']}"
                      f"/judge-{versions['judge']}",
        }

    async def runs(self, experiment: Optional[str] = None) -> List[Dict[str, Any]]:
        found = await self.store.find(RUNS, {"experiment": experiment} if experiment else None, sort_desc="started_at")
        return [self.view(run) for run in found]

    async def run(self, id: str) -> Optional[Record]:
        return await self.store.find_one(RUNS, {"id": id})

    async def sessions(self, id: str) -> List[Dict[str, Any]]:
        found = await self.store.find(SESSIONS, {"run": id}, leave_out=("_id", *BIG))
        return sorted(found, key=lambda session: session["n"])

    async def session(self, id: str, n: int) -> Optional[Dict[str, Any]]:
        session = await self.store.find_one(SESSIONS, {"id": f"{id}-{n}"})
        if not session:
            return None
        record = await self.store.find_one(RECORDS, {"key": session["record"]}) if session["record"] else None
        return {**{k: v for k, v in session.items() if k != "_id"}, "record": record and record["shown"]}

    def expected_usd(self, experiment: Experiment, part_id: str, runs: Sequence[Dict[str, Any]]) -> float:
        """What a run will cost, going by the last one with the same model."""
        if not self.chat or not self.chat.costs_money:
            return 0.0
        model = self.chat.versions()["model"]
        last = next((r for r in runs if r["experiment"] == experiment.id and r["counted"] and r["versions"]["model"] == model), None)
        each = last["cost_usd"] / last["sessions_planned"] if last else self.chat.typical_usd
        return round(each * len(experiment.part(part_id).questions), 4)

    # Running

    async def start(self, experiment: Experiment, part_id: str, started_by: Dict[str, str]) -> Record:
        part = experiment.part(part_id)
        if why := self.why_not():
            raise NotNow(why)
        if len(part.questions) > self.limits.sessions:
            raise NotNow(f"This has {len(part.questions)} questions, and a run may ask {self.limits.sessions}")
        runs = await self.runs()
        if any(run["state"] == "running" for run in runs):
            raise NotNow("Another run is going on. Please wait until it's finished.")
        if len(runs) >= self.limits.keep_runs:  # Runs are never deleted to make room: the history is the point
            raise NotNow("There is no room for more runs", over_limit=True)
        needed, left = self.expected_usd(experiment, part_id, runs), (await self.budget.status())["left_today_usd"]
        if needed > left:
            raise NotNow(f"This run needs about ${needed:.3f}, and ${left:.3f} is left for today. Please try again tomorrow.",
                         over_limit=True)
        if not await self.budget.count_start():
            raise NotNow("There were enough runs for today. Please try again tomorrow.", over_limit=True)
        now = _now().isoformat()
        measures = [{"id": m.id, "title": m.title, "success": m.success, "judged_by": m.judged_by} for m in experiment.measures]
        run = {
            "id": uuid.uuid4().hex, "revision": 0, "experiment": experiment.id, "part": part.id, "part_title": part.title,
            "purpose": part.purpose, "state": "running", "started_by": started_by, "started_at": now, "updated_at": now,
            "finished_at": None, "live": self._live, "real_model": self.chat.costs_money,
            "versions": self._versions(experiment, part.id), "sessions_planned": len(part.questions), "working_seconds": 0.0,
            **totals(measures, []),
        }
        await self.store.insert(RUNS, run)
        return run

    async def step(self, run: Record) -> Dict[str, Any]:
        """Ask the next few questions. Returns {"run", "problem"}: with a problem, going on at once is no use."""
        if run["state"] == "finished":
            return {"run": self.view(run), "problem": None}
        if why := self._why_over(run):
            raise NotNow(why)
        started = time.monotonic()
        experiment = self.experiments[run["experiment"]]
        run = await self.store.update_one(RUNS, {"id": run["id"]}, {"updated_at": _now().isoformat()}) or run
        day, wanted = today(), await self._next(run, experiment)
        reserved = 0
        if self.chat.costs_money:
            while reserved < len(wanted) and await self.budget.reserve(day, RESERVE_USD):
                reserved += 1
            if wanted and not reserved:
                return {"run": self.view(run), "problem": "The limit for today is reached. The run can go on tomorrow."}
            wanted = wanted[:reserved]
        spent, outcomes = 0.0, []
        try:
            for outcome in await asyncio.gather(*(self._claim_and_do(run, experiment, *item) for item in wanted),
                                                return_exceptions=True):
                if isinstance(outcome, BaseException):  # Such as the database. The question is tried again later
                    logger.error("A question of an experiment was lost: %s", type(outcome).__name__)
                    outcomes.append(False)
                    spent += RESERVE_USD if self.chat.costs_money else 0
                elif outcome is not None:  # None: another request took it
                    outcomes.append(outcome[0])
                    spent += outcome[1]
        finally:
            if reserved:
                await self.budget.settle(day, reserved * RESERVE_USD, spent)
        run = await self._add_up(run["id"], time.monotonic() - started)
        failed = outcomes and not any(outcomes) and run["state"] != "finished"
        return {"run": self.view(run), "problem": "The last questions got no answer. The model may be busy. Please go on in a minute."
                if failed else None}

    async def _next(self, run: Record, experiment: Experiment) -> List[tuple]:
        """The questions to ask now: (number, question, its session if it was tried before). New ones first."""
        tried = {session["n"]: session for session in await self.sessions(run["id"])}
        questions = list(enumerate(experiment.part(run["part"]).questions, start=1))
        new = [(n, question, None) for n, question in questions if n not in tried]
        again = [(n, question, tried[n]) for n, question in questions if n in tried and (
            tried[n]["state"] == "waiting" or (tried[n]["state"] == "asking" and _age(tried[n]["claimed_at"]) > QUIET))]
        return [*new, *sorted(again, key=lambda item: item[2]["tries"])][:self.limits.at_once]

    async def _claim(self, run: Record, n: int, question: Question, tried: Optional[Record]) -> Optional[Record]:
        """Take a question, so that nobody else asks it too. None if somebody was faster."""
        now = _now().isoformat()
        if tried:
            return await self.store.update_one(
                SESSIONS, {"id": tried["id"], "state": tried["state"], "claimed_at": tried["claimed_at"]},
                {"state": "asking", "claimed_at": now, "tries": tried["tries"] + 1})
        session = {
            "id": f"{run['id']}-{n}", "run": run["id"], "n": n, "state": "asking", "claimed_at": now, "tries": 1,
            "question_id": question.id, "patient": question.patient, "question": question.text, "expected": question.expected,
            "started_at": now, "finished_at": None, "turns": [], "record": None, "results": {}, "errors": [], "refused": None,
            "provider": None, "seconds": None, "cost_usd": 0.0, "cost_estimated": False,
        }
        try:
            await self.store.insert(SESSIONS, session)
        except DuplicateRecordError:
            return None
        return session

    async def _claim_and_do(self, run: Record, experiment: Experiment, n: int, question: Question,
                            tried: Optional[Record]) -> Optional[tuple]:
        """Ask and judge one question. Returns (did it work, what it cost), or None if somebody else has it."""
        session = await self._claim(run, n, question, tried)
        if not session:
            return None
        before = session["cost_usd"]
        mine = {"id": session["id"], "claimed_at": session["claimed_at"]}  # Not if it was given up and taken by another

        async def save(**changes) -> None:
            session.update(changes)
            await self.store.update_one(SESSIONS, mine, changes)

        try:
            answer = await self._answer(session, question, save)
            judged = await experiment.judge(question, answer, self._judge_model)
        except (ChatFailed, JudgeFailed) as error:
            await save(state="failed" if session["tries"] >= TRIES else "waiting", finished_at=_now().isoformat(),
                       cost_usd=round(session["cost_usd"] + error.cost_usd, 8),
                       cost_estimated=session["cost_estimated"] or bool(error.cost_usd),
                       errors=[*session["errors"], {"at": _now().isoformat(), "error": str(error)}])
            return False, session["cost_usd"] - before
        await save(state="done", finished_at=_now().isoformat(), cost_usd=round(session["cost_usd"] + judged.cost_usd, 8),
                   results={id: verdict._asdict() for id, verdict in judged.verdicts.items()})
        return True, session["cost_usd"] - before

    async def _answer(self, session: Record, question: Question, save) -> Answer:
        """Ask the chat. If it answered before and only the judge failed, that answer is judged, not a new one."""
        if session["turns"]:
            said, kept = session["turns"][-1], await self.store.find_one(RECORDS, {"key": session["record"]})
            return Answer(said["text"], kept["record"], kept["shown"], said["seconds"], 0.0, False, said["provider"],
                          said["refused"], said["reason"])
        asked_at = _now().isoformat()
        answer = await self.chat.ask(question.patient, question.text)
        # What the chat knew, so that anyone can check the answer later. Most questions about a patient share one
        kept = {"patient": question.patient, "record": answer.record, "shown": answer.shown}
        key = fingerprint(kept)
        try:
            await self.store.insert(RECORDS, {"key": key, **kept})
        except DuplicateRecordError:
            pass
        await save(
            turns=[{"role": "user", "text": question.text, "at": asked_at},
                   {"role": "assistant", "text": answer.text, "at": _now().isoformat(), "seconds": answer.seconds,
                    "provider": answer.provider, "refused": answer.refused, "reason": answer.reason}],
            record=key, seconds=answer.seconds, provider=answer.provider, refused=answer.refused,
            cost_usd=round(session["cost_usd"] + answer.cost_usd, 8),
            cost_estimated=session["cost_estimated"] or answer.cost_estimated,
        )
        return answer

    async def _add_up(self, id: str, seconds: float) -> Record:
        """Save the run's totals. Always from all its sessions, so steps at the same time can't lose or double anything."""
        while True:
            run = await self.run(id)
            sessions = await self.sessions(id)
            now = _now().isoformat()
            changes = {**totals(run["measures"], sessions), "updated_at": now, "revision": run["revision"] + 1,
                       "working_seconds": round(run["working_seconds"] + seconds, 1)}
            if run["state"] != "finished" and changes["sessions_done"] + changes["sessions_failed"] == run["sessions_planned"]:
                changes.update(state="finished", finished_at=now)
            if saved := await self.store.update_one(RUNS, {"id": id, "revision": run["revision"]}, changes):
                return saved
