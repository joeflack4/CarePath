#!/usr/bin/env python3
"""
Proof that a case which waits for a person survives a restart of this repository's agent service (docs/design-agent-on-aws.md).

It starts the app on this computer and the containers of docker-compose.temporal.yml (Postgres, Temporal, the API and the worker),
opens a case that needs an approval, stops containers while it waits, starts them again, approves, and checks the end.
The model is the script, so it costs nothing. The keys are made for each run and kept nowhere. Needs Docker.

    python scripts/restart_test.py                  the worker is stopped and started while the case waits
    python scripts/restart_test.py --hard           the Temporal server and the API too
    python scripts/restart_test.py --while-stopped  the case is approved while no worker runs
    python scripts/restart_test.py --all            all of these, one after another, the last one hard too

It exits with 1 if anything is not as it should be.
"""
import argparse
import os
import secrets
import socket
import subprocess
import sys
import tempfile
import threading
import time
from datetime import datetime
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent
COMPOSE = ["docker", "compose", "-f", str(ROOT / "docker-compose.temporal.yml")]
SCENARIO = "hemoglobin-code"  # The lab used its own code. Matching it to a standard one needs a person


class Wrong(Exception):
    """Something isn't as it should be."""


def log(text: str) -> None:
    print(f"{datetime.now().astimezone().isoformat(timespec='milliseconds')}  {text}", flush=True)


def check(true: object, what: str) -> None:
    if not true:
        raise Wrong(what)
    log(f"  ok: {what}")


def free_port() -> int:
    with socket.socket() as found:
        found.bind(("127.0.0.1", 0))
        return found.getsockname()[1]


def until(what: str, ask, seconds: float = 120):
    """Ask again until there's an answer."""
    deadline = time.monotonic() + seconds
    while True:
        try:
            if answer := ask():
                return answer
        except httpx.HTTPError:
            pass
        if time.monotonic() > deadline:
            raise Wrong(f"Not within {seconds:.0f} seconds: {what}")
        time.sleep(0.3)


class Setup:
    def __init__(self, folder: str):
        self.folder, self.app_port, self.agents_port = folder, free_port(), free_port()
        app_key, pass_key = secrets.token_hex(32), secrets.token_hex(32)
        self.env = {**os.environ, "AGENT_SERVICE_APP_KEY": app_key, "AGENT_SERVICE_PASS_KEY": pass_key,
                    "AGENTS_TOOLS_URL": f"http://host.docker.internal:{self.app_port}/agent-tools",
                    "AGENTS_PORT": str(self.agents_port), "TEMPORAL_PORT": str(free_port()), "TEMPORAL_UI_PORT": str(free_port()),
                    "DEFAULT_LLM_MODE": "mock", "HF_API_TOKEN": ""}
        self.service = httpx.Client(base_url=f"http://127.0.0.1:{self.agents_port}", timeout=30,
                                    headers={"Authorization": f"Bearer {app_key}", "X-Org-Id": "carepath"})
        self.app = httpx.Client(base_url=f"http://127.0.0.1:{self.app_port}/api", timeout=200)
        self.server = None

    def compose(self, *args: str, quiet: bool = False) -> str:
        if not quiet:
            log(f"docker compose {' '.join(args)}")
        done = subprocess.run([*COMPOSE, *args], env=self.env, cwd=ROOT, capture_output=True, text=True)
        if done.returncode:
            raise Wrong(f"docker compose {args[0]} failed: {done.stderr[-2000:]}")
        return done.stdout

    def start_app(self) -> None:
        """The combined app on this computer, with its data in memory and the agent service's address."""
        dist = Path(self.folder) / "dist"
        dist.mkdir()
        (dist / "index.html").write_text("<title>CarePath</title>")
        env = {**self.env, "DATA_STORE": "memory", "AGENTS_DATABASE_URL": "", "ENVIRONMENT": "", "FRONTEND_DIST": str(dist),
               "AGENT_SERVICE_URL": f"http://127.0.0.1:{self.agents_port}", "AGENT_CASES_PER_MINUTE": "0", "MLLP_PORT": "0",
               "TYPESAFE_API_KEY": "", "SAMPLE_PAUSE_SECONDS": "0"}
        host = "127.0.0.1" if sys.platform == "darwin" else "0.0.0.0"  # On Linux the containers come from another address
        output = (Path(self.folder) / "app.log").open("w")
        self.server = subprocess.Popen([sys.executable, "-m", "uvicorn", "service_combined.main:app", "--host", host, "--port", str(self.app_port)],
                                       cwd=ROOT, env=env, stdout=output, stderr=subprocess.STDOUT)
        until("the app answers", lambda: self.app.get("/health").status_code == 200, 60)
        check(self.app.post("/auth/login", json={"role": "admin"}).status_code == 200, f"the app runs on port {self.app_port}")

    def ready(self) -> None:
        until("the agent service reaches Temporal", lambda: self.service.get("/api/ready").status_code == 200)

    def worker_ready(self) -> None:
        ask = "import urllib.request as u; u.urlopen('http://localhost:8004/api/ready')"
        until("the worker takes work", lambda: subprocess.run(
            [*COMPOSE, "exec", "-T", "agents-worker", "python", "-c", ask], env=self.env, cwd=ROOT, capture_output=True).returncode == 0)
        log("the worker takes work")

    def running(self) -> list:
        return sorted(self.compose("ps", "--services", "--status", "running", quiet=True).split())

    def case(self, id: str) -> dict:
        return self.app.get(f"/agents/cases/{id}").raise_for_status().json()

    def run(self, id: str) -> dict:
        return self.service.get(f"/v1/runs/{id}").raise_for_status().json()


def survives(setup: Setup, hard: bool, while_stopped: bool) -> None:
    log(f"=== A case that waits: {'worker, Temporal server and API' if hard else 'the worker'} restarted, "
        f"approved {'while no worker runs' if while_stopped else 'after the restart'} ===")
    case = setup.app.post("/agents/cases", json={"scenario": SCENARIO}).raise_for_status().json()
    id = f"case-case-{case['id']}"  # The app asks with "case-<its id>", and the workflow is "case-<that>". The page isn't told
    log(f"case {case['id']} ({case['title']}), run {id}")
    pending = case["pending"]
    check(case["state"] == "waiting" and pending["tool"] == "add_code_match", f"the case waits for a person to approve {pending['args']}")
    before = setup.run(id)
    check(before["status"] == "waiting_for_approval" and before["engine"] == "temporal" and before["approval"]["id"] == case["pending"]["id"],
          "the Temporal workflow waits for the same action")

    stopped = ["agents-worker", *(["agents-api", "temporal"] if hard else [])]
    setup.compose("stop", *stopped)
    check(not set(stopped) & set(setup.running()), f"stopped: {', '.join(stopped)}. Running: {', '.join(setup.running())}")
    if hard:
        setup.compose("start", "temporal", "agents-api")
        setup.ready()
    check("agents-worker" not in setup.running(), "no worker runs")
    kept = setup.run(id)
    check(kept["status"] == "waiting_for_approval" and kept["approval"] == before["approval"] and kept["steps"] == before["steps"],
          f"the case still waits, with its {len(kept['steps'])} steps")
    check(setup.case(case["id"])["state"] == "waiting", "the app still shows it waiting")

    answer, body = {}, {"action_id": case["pending"]["id"], "approve": True}

    def approve() -> None:
        try:
            answer["case"] = setup.app.post(f"/agents/cases/{case['id']}/decision", json=body).raise_for_status().json()
        except Exception as error:
            answer["error"] = error

    deciding = threading.Thread(target=approve, daemon=True)
    if while_stopped:
        log("approving while no worker runs")
        deciding.start()
        run = until("the decision has arrived", lambda: (found := setup.run(id))["status"] == "running" and found, 20)
        time.sleep(3)
        check("agents-worker" not in setup.running() and setup.run(id)["steps"] == before["steps"] and run["approval"] is None,
              "the decision is kept by Temporal: the run shows as running, and nothing happens yet")
    setup.compose("start", "agents-worker")
    setup.worker_ready()
    if not while_stopped:
        log("approving")
        deciding.start()
    deciding.join(180)
    check("case" in answer, f"the approval was taken ({answer.get('error', 'no error')})")

    case = until("the case ends", lambda: (found := setup.case(case["id"]))["state"] not in ("running", "waiting") and found)
    log(f"the case ended: {case['state']}, {case['outcome']}. “{case['summary']}”")
    check((case["state"], case["outcome"]) == ("done", "fixed"), "it ended as fixed")
    confirmed = case["confirmed"] is True and case["right"] is True and not case["false_success"]
    check(confirmed, f"the record confirms it: {case['confirmation']['detail']}")
    run = setup.run(id)
    used = [step["tool"] for step in run["steps"] if step["kind"] == "tool" and not step["refused"]]
    shown = [step["tool"] for step in case["steps"] if step["kind"] == "tool" and not step.get("refused")]
    check(used.count("replay_message") == shown.count("replay_message") == 1, "exactly one replay")
    matches = [f"{match['local_code']} to {match['standard_code']}" for match in case["code_matches"]]
    check(used.count("add_code_match") == shown.count("add_code_match") == len(matches) == 1, f"exactly one match: {', '.join(matches)}")
    check([step["kind"] for step in run["steps"]].count("approval") == 1, "one approval")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--hard", action="store_true", help="restart the Temporal server and the API too")
    parser.add_argument("--while-stopped", action="store_true", help="approve while no worker runs")
    parser.add_argument("--all", action="store_true", help="every variant")
    parser.add_argument("--keep", action="store_true", help="leave the containers running at the end")
    args = parser.parse_args()
    variants = [(False, False), (True, False), (False, True), (True, True)] if args.all else [(args.hard, args.while_stopped)]
    with tempfile.TemporaryDirectory() as folder:
        setup, ours, failed = Setup(folder), False, None
        try:
            if setup.compose("ps", "-q", quiet=True).strip():
                raise Wrong("The containers of docker-compose.temporal.yml are there already. Stop them first: this test only stops its own")
            ours = True
            setup.start_app()
            setup.compose("up", "--build", "--detach")
            setup.ready()
            setup.worker_ready()
            log(f"running: {', '.join(setup.running())}")
            for hard, while_stopped in variants:
                survives(setup, hard, while_stopped)
        except (Wrong, httpx.HTTPError) as error:
            failed = error
            log(f"FAILED: {error}")
            if ours:
                print(subprocess.run([*COMPOSE, "logs", "--tail", "40"], env=setup.env, cwd=ROOT, capture_output=True, text=True).stdout)
                print((Path(folder) / "app.log").read_text()[-3000:] if (Path(folder) / "app.log").exists() else "")
        finally:
            if setup.server:
                setup.server.terminate()
                setup.server.wait(10)
            if ours and not args.keep:
                setup.compose("down")  # Its database stays in the volume
    log(f"{'FAILED' if failed else 'PASSED'}: {len(variants)} variant(s)")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
