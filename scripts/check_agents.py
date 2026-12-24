#!/usr/bin/env python3
"""
After a deploy: does the agent service work with this app, and do both have the agent of this commit? Starts one case, and
compares the versions. With the scripted model, which always does the same, the case includes an approval and has to end right.
Does nothing where the agents run in the app itself.

  python scripts/check_agents.py URL TARGET          # TARGET as in deploy/targets.json. A closed copy needs GATE_PASSWORD too

The case costs less than $0.001 and counts towards that copy's daily limit. Needs httpx.
"""
import json
import os
import sys
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent
# Always version 2, the one that the service runs, whatever AGENT_DEFAULT_VERSION says
CASE = "never-sent"  # The shortest one, and it needs no person
SCRIPTED_CASE = "hemoglobin-code"  # Uses every kind of call: tools, evidence, an approval, a change and the check
TRIES, WAIT = 2, 60  # Seconds between them: the service may be busy or slow to start


def ask(url: str) -> dict:
    """The versions that the app and the service name, and how the case went."""
    password = os.environ.get("GATE_PASSWORD", "").strip()
    with httpx.Client(base_url=url.rstrip("/"), timeout=200, auth=("carepath", password) if password else None) as client:
        client.post("/api/auth/login", json={"role": "admin"}).raise_for_status()
        app = client.get("/api/agents/scenarios").raise_for_status().json()
        scripted = app["model"] == "scripted"
        case = client.post("/api/agents/cases", json={"scenario": SCRIPTED_CASE if scripted else CASE, "version": 2}).raise_for_status().json()
        if scripted and case["state"] == "waiting":
            decision = {"action_id": case["pending"]["id"], "approve": True}
            case = client.post(f"/api/agents/cases/{case['id']}/decision", json=decision).raise_for_status().json()
    return {"app": app.get("agent_version"), "loop": case.get("loop"), "service": case.get("agent_version"), "said": case.get("summary"),
            "wrong": scripted and not case.get("right")}


def main() -> int:
    url, target = sys.argv[1:]
    if not json.loads((ROOT / "deploy" / "targets.json").read_text())[target].get("agents", {}).get("enabled"):
        print(f"The agents of {target} run in the app itself, so there is no agent service to check")
        return 0
    wanted = json.loads((ROOT / "agents" / "agents.json").read_text(encoding="utf-8"))["agents"]["clinic_service"]["version"]
    for attempt in range(1, TRIES + 1):
        try:
            found = ask(url)
        except (httpx.HTTPError, ValueError) as error:
            found, problem = {}, f"The case could not be started: {error or type(error).__name__}"
        else:
            problem = "The app uses its own loop, not the agent service" if found["loop"] != "multipaas" else \
                f"The agent service didn't take the case: {found['said']}" if not found["service"] else \
                f"The scripted case didn't end right: {found['said']}" if found["wrong"] else None
        if not problem:
            break
        print(f"Try {attempt} of {TRIES}: {problem}", flush=True)
        if attempt < TRIES:
            time.sleep(WAIT)
    else:
        print("::error::The agent service did not pass its check")
        return 1
    if {found["app"], found["service"]} != {wanted}:
        print(f"::error::This commit has version {wanted} of the agent, the app has {found['app']}, and the agent service has {found['service']}")
        return 1
    print(f"The app and the agent service both have version {wanted} of the agent")
    return 0


if __name__ == "__main__":
    sys.exit(main())
