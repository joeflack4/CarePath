#!/usr/bin/env python3
"""
Write agents/agents.json, which tells CarePath's copy of MultiPaaS what the clinic service agent is: version 2, as in features/agents.

  python scripts/make_agents_file.py

Run it after a change to the prompt or the tools, and deploy the service again. tests/test_agent_service.py fails if the file is out of date.
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from features.agents.desk import BY_NAME, OUTCOMES, TOOLS  # noqa: E402
from features.agents.runner import SUCCESS, VERSIONS  # noqa: E402
from features.agents.service_client import AGENT  # noqa: E402

FILE = ROOT / "agents" / "agents.json"


def content() -> dict:
    version, finish = VERSIONS[2], BY_NAME["finish"]
    # The service has its own "finish", so what ours says about the endings goes into the instructions
    instructions = f"{version.prompt}\nThe outcomes of finish: {finish.description.removeprefix('End the case. ')} " \
                   f"Its answer: {finish.arguments['summary']['description'].lower()}."
    return {"agents": {AGENT: {
        "version": str(version.number),
        "instructions": instructions,
        "tools": [{
            "name": tool.name, "title": tool.what, "description": tool.description, "changes": tool.risk != "read", "mode": tool.normal,
            **({"evidence": True} if tool.name == "add_code_match" else {}), "parameters": tool.schema()["function"]["parameters"],
        } for tool in TOOLS if tool is not finish],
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
    }}}


def text() -> str:
    return json.dumps(content(), indent=2, ensure_ascii=False) + "\n"


if __name__ == "__main__":
    FILE.parent.mkdir(exist_ok=True)
    FILE.write_text(text(), encoding="utf-8")
    print(f"Wrote {FILE.relative_to(ROOT)}")
