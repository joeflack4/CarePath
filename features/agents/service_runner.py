"""
Runs version 2 cases through MultiPaaS, a service that has the loop: it asks the model, applies the rules and calls CarePath's tools.

CarePath keeps the rest: the data, the tools (service_tools.py), the visitor's switches, approvals, and the check of the result.
Two write to a case meanwhile. The tools write its matches and notes, and this writes everything else.
"""
import asyncio
import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Awaitable, Callable, Dict, Optional

from features.agents.desk import OUTCOMES, TOOLS, Desk
from features.agents.model import ModelError
from features.agents.runner import BUILT_IN, CASES, MULTIPAAS, PAUSED, GetControls, Runner
from features.agents.service_client import Run, ServiceClient
from features.agents.service_file import AGENT_VERSION
from features.agents.service_steps import DONE, NO_AGAIN, OFF_NOW, ON, first_claim, met_a_pause, steps_of, taken_away, words

logger = logging.getLogger(__name__)
BY_TOOLS = ("matches", "notes_to_lab")  # The fields that only the tools write
STRICTNESS = ("on", "ask", "off")
RUNNING, WAITING = "running", "waiting_for_approval"  # A run's status
MODEL_IS_DOWN = "The model couldn't be reached"  # The service's words
SILENT = timedelta(seconds=45)  # A running case that showed no sign of life for so long died with its app. Several times `beat_every`
RESTARTED = "It stopped because the app restarted."

Save = Callable[[], Awaitable[None]]


class Halt(Exception):
    """The case has to stop here. The message says why, for the visitor."""


def _utc() -> datetime:
    return datetime.now(timezone.utc)


def _now() -> str:
    return _utc().isoformat(timespec="milliseconds")


def stricter(settings: Dict[str, str]) -> Dict[str, str]:
    """The visitor's switches that are stricter than the agents file. The service can't be asked for looser ones."""
    return {tool.name: settings[tool.name] for tool in TOOLS
            if tool.name in settings and STRICTNESS.index(settings[tool.name]) > STRICTNESS.index(tool.normal)}


class ServiceRunner(Runner):
    """Like Runner, and it still runs version 1 with the built-in loop, as well as cases that began there."""

    look_every = 1.0  # Seconds. As often as the page asks for the steps
    hold = 25.0  # Seconds that one request stays open. On Cloud Run the service only works while one is
    beat_every = 10.0  # Seconds between the signs of life of a case that is being worked on
    most = 150.0  # Seconds for one start or decision. Less than Cloud Run's 300 and messages.STUCK_AFTER

    def __init__(self, *args: Any, service: ServiceClient, **more: Any):
        super().__init__(*args, **more)
        self.service = service
        self._waking: Optional[asyncio.Task] = None

    def loop(self, version: int) -> str:
        return MULTIPAAS if version == 2 else BUILT_IN

    def wake(self) -> None:
        """Start the service without waiting for it."""
        if not self._waking or self._waking.done():
            self._waking = asyncio.create_task(self.service.wake())

    def _decided(self, case: Dict[str, Any], pending: Dict[str, Any], approve: bool, by: str) -> None:
        if case.get("loop") != MULTIPAAS:
            return super()._decided(case, pending, approve, by)
        case["queue"] = [{"approval": pending["id"], "approve": approve, "by": by}]

    async def _work(self, case: Dict[str, Any], controls: GetControls) -> Dict[str, Any]:
        if case.get("loop") != MULTIPAAS:
            return await super()._work(case, controls)
        beat = asyncio.create_task(self._beat(case["id"]))
        try:
            return await self._work_with_service(case, controls)
        finally:
            beat.cancel()
            await asyncio.gather(beat, return_exceptions=True)

    async def _beat(self, id: str) -> None:
        """Show that this copy of the app is still working on the case, also while it only waits for the service."""
        while True:
            await asyncio.sleep(self.beat_every)
            try:
                await self.store.update_one(CASES, {"id": id, "state": "running"}, {"updated_at": _now()})
            except Exception as error:
                logger.warning("No sign of life saved for agent case %s: %s", id, type(error).__name__)

    async def stop_left_behind(self) -> None:
        """
        At the start: end the cases that died with an earlier copy of the app, and their runs in the service.

        During a deploy that copy may still be at work. So a case is only ended once it has shown no sign of life for a while.
        """
        try:
            found = await self.store.find(CASES, {"state": "running", "loop": MULTIPAAS}, leave_out=("messages", "steps", "raw"))
            watched = {case["id"] for case in found}
            while watched:
                watched = {id for id in watched if await self._may_be_alive(id)}
                if watched:
                    await asyncio.sleep(self.beat_every)
        except Exception as error:  # The app works without this. The page shows such a case as stopped anyway
            logger.warning("Looking for cases left behind failed: %s", type(error).__name__)

    async def _may_be_alive(self, id: str) -> bool:
        """Is somebody still working on this case? If it's dead, end it."""
        case = await self.store.find_one(CASES, {"id": id})
        if not case or case["state"] != "running":
            return False
        if _utc() - datetime.fromisoformat(case["updated_at"]) < SILENT:
            return True
        # With the time we just read, so that this fails if there was a sign of life after all, or another copy was quicker
        ended = await self.store.update_one(CASES, {"id": id, "state": "running", "updated_at": case["updated_at"]}, {
            "state": "stopped", "summary": RESTARTED, "queue": [], "pending": None, "waiting_for": None, "updated_at": _now()})
        if not ended:
            return True
        logger.info("Agent case %s was left behind by an earlier copy of the app, so it was stopped", id)
        if case["run_id"]:  # From here on its tools are refused, so a run that can't be stopped soon ends too
            try:
                await self.service.stop(case["run_id"], wait=0)
            except Exception as error:
                logger.warning("The run of agent case %s could not be stopped: %s", id, type(error).__name__)
        return False

    async def _work_with_service(self, case: Dict[str, Any], controls: GetControls) -> Dict[str, Any]:
        save, why = self._saver(case, leave=BY_TOOLS), None
        try:
            async with asyncio.timeout(self.most) as limit:
                await self._bring_messages_back(case)
                await self._follow(case, controls, save)
        except Halt as halt:
            why = str(halt)
        except ModelError as error:
            case["model_failed"], why = error.transient, f"{error}."
        except Exception as error:
            if isinstance(error, TimeoutError) and limit.expired():
                why = "It took too long, so this case stopped here."
            else:
                logger.exception("Agent case %s failed", case["id"])
                why = "Something went wrong in the app."
        if why:
            await self._halt(case, why)
        case.update({field: value for field, value in (await self.store.find_one(CASES, {"id": case["id"]}) or {}).items() if field in BY_TOOLS})
        return await self._rest(case, save)

    async def _follow(self, case: Dict[str, Any], controls: GetControls, save: Save) -> None:
        """Start the run or pass on a decision, and stay with the run until it ends or a person has to decide."""
        rules = await controls()
        if rules["paused"]:
            raise Halt(PAUSED)
        if case["queue"]:
            decision = case["queue"].pop(0)
            await save()  # The tools want to see on the case that a person approved
            run = await self.service.decide(case["run_id"], decision["approval"], decision["approve"], decision["by"])
        else:
            run = await self.service.start(case["id"], case["request"], stricter(rules["tools"]))
            self._compare_versions(case, run)
        while True:
            self._take(case, run)
            if run["status"] == RUNNING:
                await save()
                run = await self._until_it_rests(case, run["id"], controls, save)
                continue
            if run["status"] != WAITING:
                self._ended(case, run)
                return
            asked, rules = run["approval"], await controls()
            args = words(asked["arguments"])
            if rules["paused"]:
                raise Halt(PAUSED)
            answer = await self._own_answer(case, asked["tool"], args, rules["tools"])
            if not answer:
                self._wait(case, asked["id"], asked["tool"], args, asked["evidence"])
                await save()
                return
            run = await self.service.decide(run["id"], asked["id"], answer in (ON, DONE), answer)

    @staticmethod
    def _compare_versions(case: Dict[str, Any], run: Run) -> None:
        """Only at the start: a run that waited for a person while a new version was deployed rightly names the old one."""
        theirs = case["agent_version"] = run.get("agent_version")
        if theirs != AGENT_VERSION:
            logger.error("The agent service has version %s of the agent, but this app has %s. Deploy both from the same commit",
                         theirs, AGENT_VERSION)

    async def _until_it_rests(self, case: Dict[str, Any], id: str, controls: GetControls, save: Save) -> Run:
        """Keep one request open, so that the service goes on working. Meanwhile show the steps, and notice a pause."""
        held = asyncio.create_task(self.service.get(id, wait=self.hold))
        try:
            while True:
                await asyncio.wait({held}, timeout=self.look_every)
                if held.done():
                    return held.result()
                if (await controls())["paused"]:
                    raise Halt(PAUSED)
                seen, run = len(case["steps"]), await self.service.look(id)
                if run and run["status"] == RUNNING:
                    self._take(case, run)
                if len(case["steps"]) != seen:
                    await save()
        finally:
            held.cancel()
            await asyncio.gather(held, return_exceptions=True)

    async def _own_answer(self, case: Dict[str, Any], tool: str, args: Dict[str, str], settings: Dict[str, str]) -> Optional[str]:
        """The service asks whenever the agents file or the run says so. If CarePath knows the answer, no person is asked."""
        if settings[tool] == "off":
            return OFF_NOW
        if Desk.what(tool, args) in case["said_no"]:  # Other reasons for the same change don't make it another one
            return NO_AGAIN
        if await self._desk(case).done_before(tool, args):
            return DONE
        return ON if settings[tool] == "on" else None

    def _take(self, case: Dict[str, Any], run: Run) -> None:
        """Bring the case up to date with its run."""
        steps = steps_of(run, case["planted_fault"])
        if len(steps) < len(case["steps"]):
            steps = case["steps"]  # The service hasn't noted the decision yet that we just passed on
        for old, new in zip(case["steps"], steps):
            if old["kind"] == new["kind"] == "approval" and old.get("second_opinion"):
                new["second_opinion"] = old["second_opinion"]
        case.update(
            run_id=run["id"], engine=run.get("engine"), model="scripted" if run["model"] == "mock" else run["model"], steps=steps, said=first_claim(steps),
            model_calls=run["model_calls"], cost_usd=run["cost_usd"], refused_claims=run["refused_claims"],
            blocked=case["blocked"] or taken_away(steps),
        )

    def _ended(self, case: Dict[str, Any], run: Run) -> None:
        if met_a_pause(case["steps"]):  # The model was quicker than we were to stop the run
            self._stop(case, PAUSED)
            return
        if run["status"] == "done" and run["outcome"] in OUTCOMES:
            case.update(state="done", outcome=run["outcome"], summary=run["answer"])
            return
        case["model_failed"] = run["reason"] == MODEL_IS_DOWN
        self._stop(case, f"{(run['reason'] or 'The agent service ended the case').rstrip('.')}.")

    async def _halt(self, case: Dict[str, Any], why: str) -> None:
        """End the run too. If that fails, its tools are refused anyway, because the case isn't running any more."""
        if case["run_id"]:
            try:
                run = await self.service.stop(case["run_id"])
                self._take(case, run)
                if run["status"] == "done":  # It was quicker
                    return self._ended(case, run)
            except Exception as error:
                logger.warning("The run of agent case %s could not be stopped: %s", case["id"], type(error).__name__)
        self._stop(case, why)
