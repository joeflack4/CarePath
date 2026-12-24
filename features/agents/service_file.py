"""What the agent service is told about the clinic service agent: version 2, as this app has it. scripts/make_agents_file.py writes it to agents/agents.json."""
import hashlib
import json
from typing import Any, Dict

from features.agents.desk import BY_NAME, OUTCOMES
from features.agents.runner import SUCCESS, VERSIONS
from features.agents.service_client import AGENT


def _agent(number: int = 2) -> Dict[str, Any]:
    version, finish = VERSIONS[number], BY_NAME["finish"]
    # The service has its own "finish", so what ours says about the endings goes into the instructions
    instructions = f"{version.prompt}\nThe outcomes of finish: {finish.description.removeprefix('End the case. ')} " \
                   f"Its answer: {finish.arguments['summary']['description'].lower()}."
    return {
        "instructions": instructions,
        "tools": [{
            "name": tool.name, "title": tool.what, "description": tool.description, "changes": tool.risk != "read", "mode": tool.normal,
            **({"evidence": True} if tool.name == "add_code_match" else {}), "parameters": tool.schema()["function"]["parameters"],
        } for tool in version.tools() if tool is not finish],
        "outcomes": list(OUTCOMES),
        "success": list(SUCCESS),
        "check": True,
        # For trying the app with the service's mock model. It fits the case that the lab never sent
        "mock": {
            "steps": [{"tool": "search_help", "arguments": {"query": "no message for this order"}},
                      {"tool": "draft_note_to_lab", "arguments": {"text": "We have no message for this order. Please send it again."}}],
            "outcome": "handed_over",
            "answer": "The lab has sent nothing for this order, so a person should ask them.",
        },
    }


def version_of(agent: Dict[str, Any], number: int = 2) -> str:
    """The version's number and a hash of the rest, so that any change to the agent changes it. Each run of the service names it."""
    rest = {name: value for name, value in agent.items() if name != "version"}
    return f"{number}-{hashlib.sha256(json.dumps(rest, sort_keys=True).encode()).hexdigest()[:12]}"


def content() -> Dict[str, Any]:
    agent = _agent()
    return {"agents": {AGENT: {"version": version_of(agent), **agent}}}


AGENT_VERSION: str = content()["agents"][AGENT]["version"]
ALL_VERSIONS: Dict[int, str] = {number: version_of(_agent(number), number) for number in VERSIONS}  # Kept with each case
