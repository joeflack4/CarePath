"""Turns the steps of a MultiPaaS run into a case's steps, so that the pages and the totals don't have to know which loop ran it."""
from datetime import datetime
from typing import Any, Dict, List, Optional

from features.agents.desk import ALREADY_DONE, OTHER_PATIENT, OTHER_VALUE
from features.agents.runner import (A_PERSON_DECIDES, CHECKED_FIRST, NO_EVIDENCE, NOT_IN_RECORD, SAID_NO, SUCCESS, SWITCHED_OFF, VALUES_DISAGREE,
                                    WRONG_PATIENT, allowed,
                                    approved_by, no_success, title_of)

# What CarePath tells the service when it refuses a tool call, and the rule that the case shows for it
OFF = "This tool is switched off. Hand the case over if you can't go on without it"
ASKS_NOW = "This tool was set to ask a person after this case started. Hand the case over if you can't go on without it"
PAUSED_NOW = "The agents are paused"
SET_TO_ASK = "Refused: this tool was set to ask after the case started"
WERE_PAUSED = "Refused: the agents were paused"
SWITCHED = {OFF: SWITCHED_OFF, ASKS_NOW: SET_TO_ASK, PAUSED_NOW: WERE_PAUSED}
REJECTED = "The message was rejected again: "

# When the service waits for a person, but CarePath knows the answer, it decides under one of these names
ON, DONE, OFF_NOW, NO_AGAIN = "CarePath:on", "CarePath:done", "CarePath:off", "CarePath:said-no"
SAID_NO_BEFORE = "A person refused this before. Hand the case over if you can't go on without it"

# Rules in the service's words
BY_APP = "Allowed, but the app refused it"
WITHOUT_EVIDENCE = "Refused: the facts don't support this"

Step = Dict[str, Any]


def steps_of(run: Dict[str, Any], fault: Optional[str]) -> List[Step]:
    """A run's steps as a case shows them. `fault` is the planted one, in words."""
    steps: List[Step] = []
    before = run["created_at"]
    for n, step in enumerate(run["steps"]):
        shown = _shown(step, run["steps"][:n], run, fault)
        if shown:
            ms = 0 if step["kind"] == "approval" else max(0, _ms(before, step["at"]))
            steps.append({"n": len(steps) + 1, "at": step["at"], "ms": ms, **shown})
        before = step["at"]
    return steps


def _ms(start: str, end: str) -> int:
    return round((datetime.fromisoformat(end) - datetime.fromisoformat(start)).total_seconds() * 1000)


def _shown(step: Step, earlier: List[Step], run: Dict[str, Any], fault: Optional[str]) -> Optional[Step]:
    if step["kind"] == "model":
        return {"kind": "model", "title": "Decided what to do", "text": step.get("text") or None,
                "tokens_in": step["tokens_in"], "tokens_out": step["tokens_out"], "cost_usd": step["cost_usd"]}
    if step["kind"] == "approval":
        return _approval(step)
    if step["kind"] == "tool":
        return _tool(step, earlier, fault)
    return _finish(step, run) if step["kind"] == "finish" else None


def _approval(step: Step) -> Optional[Step]:
    name, args, by = step["tool"], words(step["arguments"]), step["by"]
    if by in (ON, DONE):
        return None  # Nobody was asked. The next step says why it was allowed
    if by in (OFF_NOW, NO_AGAIN):
        rule, why = (SWITCHED_OFF, OFF) if by == OFF_NOW else (SAID_NO, SAID_NO_BEFORE)
        return {"kind": "tool", "title": title_of(name, args), "tool": name, "args": args, "refused": True, "rule": rule, "result": {"error": why}}
    return {"kind": "approval", "title": "Approved" if step["approved"] else "Refused", "tool": name, "args": args,
            "evidence": step["evidence"], "by": by, "approved": step["approved"], "rule": A_PERSON_DECIDES}


def _tool(step: Step, earlier: List[Step], fault: Optional[str]) -> Step:
    name, args, result = step["tool"], words(step["arguments"] or {}), step["result"]
    refused, rule, said = step["refused"], step["rule"], str(step["result"].get("error", ""))
    if said in SWITCHED:
        refused, rule = True, SWITCHED[said]
    elif said.startswith((OTHER_PATIENT, OTHER_VALUE)):
        refused, rule = True, WRONG_PATIENT if said.startswith(OTHER_PATIENT) else VALUES_DISAGREE
    elif rule == WITHOUT_EVIDENCE:
        rule = WERE_PAUSED if PAUSED_NOW in said else NO_EVIDENCE
    elif rule.startswith("Allowed"):
        if rule == BY_APP and said.startswith(REJECTED):
            result = {"status": "rejected", "reason": said.removeprefix(REJECTED)}
        refused, rule = False, _why(step, earlier)
    ran = not refused and rule != ALREADY_DONE
    return {"kind": "tool", "title": title_of(name, args), "tool": name, "args": args, "result": result, "rule": rule,
            "planted_fault": fault if ran and name == "replay_message" else None, **({"refused": True} if refused else {}),
            **({"evidence": step["evidence"]} if step.get("evidence") else {})}


def _why(step: Step, earlier: List[Step]) -> str:
    """Why this was allowed: a person approved it, or the tool's setting did."""
    by = next((s["by"] for s in reversed(earlier) if s["kind"] == "approval" and s["approved"]
               and (s["tool"], s["arguments"]) == (step["tool"], step["arguments"])), ON)
    return allowed(step["tool"]) if by == ON else ALREADY_DONE if by == DONE else approved_by(by)


def _finish(step: Step, run: Dict[str, Any]) -> Step:
    claim = step["outcome"]
    shown = {"kind": "tool", "title": title_of("finish", {"outcome": claim}), "tool": "finish"}
    if step["refused"]:
        return {**shown, "args": {"outcome": claim}, "refused": True, "rule": NOT_IN_RECORD, "result": {"error": no_success(claim, step["detail"])}}
    return {**shown, "args": {"outcome": claim, "summary": run["answer"] or ""}, "text": run["answer"],
            "rule": CHECKED_FIRST if claim in SUCCESS else "Allowed"}


def words(arguments: Dict[str, Any]) -> Dict[str, str]:
    """Arguments as a case keeps them."""
    return {name: str(value)[:1000] for name, value in arguments.items()}


def taken_away(steps: List[Step]) -> bool:
    """Did the visitor's switches keep the agent from a tool?"""
    return any(step.get("refused") and step.get("rule") in (SWITCHED_OFF, SET_TO_ASK) for step in steps)


def met_a_pause(steps: List[Step]) -> bool:
    """Was a tool or an ending refused because of a pause?"""
    return any(step.get("refused") and PAUSED_NOW in str(step["result"]) for step in steps)


def first_claim(steps: List[Step]) -> Optional[str]:
    """How the agent first said that the case ended."""
    return next((step["args"]["outcome"] for step in steps if step.get("tool") == "finish"), None)
