"""
One case, as a Temporal workflow: ask the model, apply the rules, use a tool, and again. The rules run here, outside the model.

It must do the same again when Temporal replays it, so the network is only used in activities (activities.py). Its state is a run as
the API shows it, kept in the workflow's memo too: that can be read while no worker runs.
"""
import asyncio
import copy
import json
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

from temporalio import workflow
from temporalio.common import RetryPolicy
from temporalio.exceptions import ActivityError

with workflow.unsafe.imports_passed_through():
    # One source for the words of the rules, which the app's pages show (features/agents/service_steps.py)
    from features.agents.desk import Desk
    from features.agents.runner import (A_PERSON_DECIDES, KEPT_FOR_FINISH, ONLY_FINISH, REPEATED, SAID_NO, SWITCHED_OFF,
                                        allowed, no_success)
    from features.agents.service_runner import MODEL_IS_DOWN
    from features.agents.service_steps import BY_APP, OFF, SAID_NO_BEFORE, WITHOUT_EVIDENCE

FINISH = "finish"
STRICTNESS = ("on", "ask", "off")
APPROVED, CHECK_DISAGREES = "Allowed: a person approved it", "Refused: the app's own check doesn't agree"
UNCHECKED = "Refused: the app couldn't check the evidence"
NO_ANSWER = "The app didn't answer. The change may or may not have happened."
NUDGE = "Go on with a tool, or call finish to end the case."
# Temporal refuses a memo of 2 MB, and logs a warning from 2 KB on. A case is far smaller than this, unless something long got into it
MEMO_BYTES = 100_000
MEMO_TEXT = 500  # Characters of each long text then

Run = Dict[str, Any]


@workflow.defn(name="CaseWorkflow")
class CaseWorkflow:
    def __init__(self) -> None:
        self._waiting: Optional[str] = None  # The approval that's waited for
        self._deadline: Optional[datetime] = None
        self._decision: Optional[Dict[str, Any]] = None
        self._stop_by: Optional[str] = None

    @workflow.signal
    def decide(self, approval_id: str, approve: bool, by: str, at: str) -> None:
        """A person's answer to the action that waits. `at`: when they gave it. Anything else is ignored."""
        if approval_id == self._waiting and not self._decision and datetime.fromisoformat(at) <= self._deadline:
            self._decision = {"approve": approve, "by": by}

    @workflow.signal
    def stop(self, by: str) -> None:
        self._stop_by = self._stop_by or by

    @workflow.run
    async def run(self, case: Dict[str, Any]) -> Run:
        self.case, self.run_state = case, case["run"]
        self.tools = {tool["name"]: tool for tool in case["spec"]["tools"]}
        self.messages = [{"role": "system", "content": case["spec"]["instructions"]}, {"role": "user", "content": case["message"]}]
        self.said_no: List[str] = []
        self.nudges = 0
        run, limits = self.run_state, case["limits"]
        while run["status"] == "running":
            if self._stop_by:
                self._end("stopped", "Stopped on request")
            elif run["model_calls"] >= limits["model_calls"]:
                self._end("stopped", f"It stopped at its limit of {limits['model_calls']} model calls.")
            elif run["cost_usd"] >= limits["usd"]:
                self._end("stopped", f"It stopped at its limit of ${limits['usd']:.2f}.")
            else:
                await self._turn()
            self._save()
        return run

    # One turn: the model proposes, and the rules decide

    async def _turn(self) -> None:
        run = self.run_state
        offered = self._offered()
        try:
            reply = await workflow.execute_activity(
                "ask_model", {"messages": self.messages, "tools": [self._schema(name) for name in offered]},
                start_to_close_timeout=timedelta(seconds=100), retry_policy=self._retries(4))
        except ActivityError:
            self._end("failed", MODEL_IS_DOWN)
            return
        run["model"] = reply["model"]
        run["model_calls"] += 1
        run["cost_usd"] = round(run["cost_usd"] + reply["cost_usd"], 8)
        self._step(kind="model", tokens_in=reply["tokens_in"], tokens_out=reply["tokens_out"], cost_usd=reply["cost_usd"],
                   text=reply["text"].strip() or None)
        calls = reply["calls"][:1]  # One tool at a time
        message: Dict[str, Any] = {"role": "assistant", "content": reply["text"]}
        if calls:
            message["tool_calls"] = [{"id": c["id"], "type": "function", "function": {"name": c["name"], "arguments": c["arguments"]}}
                                     for c in calls]
        self.messages.append(message)
        self._save()
        if self._stop_by:
            return
        if not calls:
            if self.nudges >= 2:
                self._end("stopped", "It stopped using its tools, so the case was closed.")
                return
            self.nudges += 1
            self.messages.append({"role": "user", "content": NUDGE})
            return
        result = await self._consider(calls[0]["name"], calls[0]["arguments"], offered)
        if result is not None:
            self.messages.append({"role": "tool", "tool_call_id": calls[0]["id"], "content": json.dumps(result)})

    def _offered(self) -> List[str]:
        """The tools the model may choose from now. After two repeats in a row, or near its limit, only finish."""
        calls_left = self.case["limits"]["model_calls"] - self.run_state["model_calls"] - 1
        used = [step for step in self.run_state["steps"] if step["kind"] in ("tool", FINISH)][-2:]
        stuck = len(used) == 2 and all(step["rule"] in (REPEATED, ONLY_FINISH) for step in used)
        return [FINISH] if calls_left < KEPT_FOR_FINISH or stuck else [*self.tools, FINISH]

    def _parameters(self, name: str) -> Dict[str, Any]:
        if name != FINISH:
            return self.tools[name]["parameters"]
        return {"type": "object", "additionalProperties": False, "required": ["outcome", "summary"], "properties": {
            "outcome": {"type": "string", "enum": self.case["spec"]["outcomes"], "description": "How the case ended"},
            "summary": {"type": "string", "description": "Two or three plain sentences for the clinic"}}}

    def _schema(self, name: str) -> Dict[str, Any]:
        description = "End the case." if name == FINISH else self.tools[name]["description"]
        return {"type": "function", "function": {"name": name, "description": description, "parameters": self._parameters(name)}}

    def _fitting(self, name: str, text: str) -> Optional[Dict[str, str]]:
        """The model's arguments if they fit the tool, else None."""
        try:
            args = json.loads(text)
        except (ValueError, RecursionError):
            return None
        if not isinstance(args, dict) or set(args) != set(self._parameters(name)["required"]):
            return None
        args = {key: str(value)[:1000] for key, value in args.items()}
        return None if name == FINISH and args["outcome"] not in self.case["spec"]["outcomes"] else args

    async def _consider(self, name: str, text: str, offered: List[str]) -> Optional[Dict[str, Any]]:
        """Apply the rules to one call. What the model is told comes back, or None if the case has ended or was stopped."""
        args = self._fitting(name, text) if name == FINISH or name in self.tools else None
        if args is None:
            problem = "Wrong arguments" if name == FINISH or name in self.tools else "Unknown tool"
            return self._note(name, {}, f"Refused: {problem.lower()}", {"error": f"{problem}. Use the tools as they're described"}, True)
        if name == FINISH:
            return await self._finish(args)
        tool = self.tools[name]
        mode = max(tool["mode"], self.run_state["tools"].get(name, "on"), key=STRICTNESS.index)
        if mode == "off":
            return self._note(name, args, SWITCHED_OFF, {"error": OFF}, True)
        if Desk.what(name, args) in self.said_no:  # Other reasons for the same change don't make it another one
            return self._note(name, args, SAID_NO, {"error": SAID_NO_BEFORE}, True)
        if not tool["changes"] and self._asked_before(name, args):
            why = "You asked this before, and nothing has changed since. Take another step, or finish as handed_over and say what you found"
            return self._note(name, args, REPEATED, {"error": why}, True)
        if name not in offered:
            return self._note(name, args, ONLY_FINISH, {"error": "All you can do now is call finish"}, True)
        evidence: List[Dict[str, Any]] = []
        if tool.get("evidence"):
            status, found = await self._call("evidence", {"tool": name, "arguments": args})
            if status != 200:
                return self._note(name, args, UNCHECKED, {"error": "It couldn't be checked"}, True)
            evidence = found["evidence"]
        if not all(fact["ok"] for fact in evidence):
            why = " ".join(f"{fact['check']}: no. {fact['detail']}" for fact in evidence if not fact["ok"])
            return self._note(name, args, WITHOUT_EVIDENCE, {"error": why}, True, evidence=evidence)
        if mode == "ask":
            return await self._ask_person(name, args, evidence)
        return await self._use(name, args, allowed(name), evidence)

    def _asked_before(self, name: str, args: Dict[str, str]) -> bool:
        """Did it ask exactly this since something last changed?"""
        for step in reversed(self.run_state["steps"]):
            if step["kind"] == "tool" and not step["refused"] and step["result"].get("error") != NO_ANSWER:
                if step["tool"] == name and step["arguments"] == args:
                    return True
                if self.tools[step["tool"]]["changes"]:
                    return False
        return False

    async def _ask_person(self, name: str, args: Dict[str, str], evidence: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
        """Wait for a decision, for as long as the limit says. Temporal keeps the wait, with or without a worker."""
        run, limit = self.run_state, timedelta(seconds=self.case["approval_seconds"])
        self._waiting, self._decision, self._deadline = workflow.uuid4().hex, None, workflow.now() + limit
        run.update(status="waiting_for_approval", approval={
            "id": self._waiting, "tool": name, "title": self.tools[name]["title"], "arguments": args, "evidence": evidence})
        self._save()
        try:
            await workflow.wait_condition(lambda: bool(self._decision or self._stop_by), timeout=limit)
        except asyncio.TimeoutError:
            pass
        decision, self._waiting = self._decision, None
        if self._stop_by:
            self._end("stopped", f"Stopped by {self._stop_by}")
            return None
        if not decision:
            self._end("stopped", "Nobody decided in time")
            return None
        run.update(status="running", approval=None)
        approve, by = decision["approve"], decision["by"]
        self._step(kind="approval", tool=name, arguments=args, evidence=evidence, approved=approve, by=by, rule=A_PERSON_DECIDES)
        self._save()
        if approve:
            return await self._use(name, args, APPROVED)
        if not by.startswith("CarePath:"):  # The app answers for itself under such a name. That isn't a person saying no
            self.said_no.append(Desk.what(name, args))
        return {"error": "A person refused this. Don't ask for it again"}

    # The tools

    async def _call(self, tool: str, arguments: Dict[str, Any]) -> tuple:
        try:
            answer = await workflow.execute_activity(
                "call_tool", {"tool": tool, "arguments": arguments, "run": self.run_state["id"], "user": self.run_state["user_id"]},
                start_to_close_timeout=timedelta(seconds=30), retry_policy=self._retries(3))
        except ActivityError:  # It didn't come back at all, such as with a worker that stopped three times
            return 0, {"error": "The app couldn't be reached"}
        return answer["status"], answer["body"]

    async def _use(self, name: str, args: Dict[str, str], rule: str, evidence: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
        status, result = await self._call(name, args)
        more = {"evidence": evidence} if evidence else {}
        if status == 200:
            return self._note(name, args, rule, result, **more)
        if 400 <= status < 500:
            return self._note(name, args, BY_APP, result, True, **more)
        if self.tools[name]["changes"]:
            return self._note(name, args, rule, {"error": NO_ANSWER}, **more)
        return self._note(name, args, rule, result, **more)

    async def _finish(self, args: Dict[str, str]) -> Optional[Dict[str, Any]]:
        claim, run = args["outcome"], self.run_state
        if claim in self.case["spec"]["success"] and self.case["spec"]["check"]:
            _, check = await self._call("check", {})
            if not check.get("confirmed"):
                detail = str(check.get("detail") or check.get("error") or "It couldn't be checked")
                run["refused_claims"] += 1
                self._step(kind=FINISH, outcome=claim, refused=True, rule=CHECK_DISAGREES, detail=detail)
                return {"error": no_success(claim, detail)}
        self._step(kind=FINISH, outcome=claim, refused=False, rule="Allowed")
        run.update(status="done", outcome=claim, answer=args["summary"])
        return None

    # Small parts

    def _step(self, **details: Any) -> None:
        steps = self.run_state["steps"]
        steps.append({"n": len(steps) + 1, "at": workflow.now().isoformat(timespec="milliseconds"), **details})

    def _note(self, tool: str, args: Dict[str, str], rule: str, result: Dict[str, Any], refused: bool = False, **more: Any) -> Dict[str, Any]:
        self._step(kind="tool", tool=tool, arguments=args, rule=rule, refused=refused, result=result, **more)
        return result

    def _end(self, status: str, reason: str) -> None:
        self.run_state.update(status=status, reason=reason, approval=None)

    def _retries(self, tries: int) -> RetryPolicy:
        return RetryPolicy(initial_interval=timedelta(seconds=self.case["retry_seconds"]), backoff_coefficient=2, maximum_attempts=tries)

    def _save(self) -> None:
        """So that the API can read the run also while no worker runs."""
        workflow.upsert_memo({"run": for_memo(self.run_state)})


def for_memo(run: Run) -> Run:
    """The run, with long texts cut if it got too big to keep. The model has them in full."""
    if len(json.dumps(run)) <= MEMO_BYTES:
        return run

    def cut(value: Any) -> Any:
        if isinstance(value, str):
            return value if len(value) <= MEMO_TEXT else f"{value[:MEMO_TEXT]}…"
        if isinstance(value, dict):
            return {key: cut(item) for key, item in value.items()}
        return [cut(item) for item in value] if isinstance(value, list) else value
    return cut(copy.deepcopy(run))
