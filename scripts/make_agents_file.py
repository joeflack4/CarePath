#!/usr/bin/env python3
"""
Write agents/agents.json, which tells CarePath's copy of MultiPaaS what the clinic service agent is: version 2, as in features/agents.

  python scripts/make_agents_file.py

Run it after a change to the prompt or the tools, and deploy the service again. Its version follows from
the rest, so it changes too. tests/test_agent_service.py fails if the file is out of date.
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from features.agents.service_file import content  # noqa: E402

FILE = ROOT / "agents" / "agents.json"


def text() -> str:
    return json.dumps(content(), indent=2, ensure_ascii=False) + "\n"


if __name__ == "__main__":
    FILE.parent.mkdir(exist_ok=True)
    FILE.write_text(text(), encoding="utf-8")
    print(f"Wrote {FILE.relative_to(ROOT)}")
