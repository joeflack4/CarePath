#!/usr/bin/env python3
"""
The restart test on AWS (docs/design-agent-on-aws.md): a case waits for a person while pods are taken away and come back.

    python scripts/restart_test_cluster.py https://<the app's address>                  the worker
    python scripts/restart_test_cluster.py https://<the app's address> --hard           Temporal and the API too
    python scripts/restart_test_cluster.py https://<the app's address> --while-stopped  approved while no worker runs

It uses the app as a visitor does, with its real model, so a case costs about half a cent and counts towards the day's limit.
kubectl must point at the cluster (make k8s-config). It exits with 1 if anything is not as it should be. Without a cluster: restart_test.py.
"""
import argparse
import subprocess
import sys
import threading
import time

import httpx

from restart_test import Wrong, check, log, until

NAMESPACE = "carepath-demo"
TOOK_PART = ["agents-worker", "agents-api", "temporal"]


def kubectl(*args: str) -> str:
    done = subprocess.run(["kubectl", "-n", NAMESPACE, *args], capture_output=True, text=True)
    if done.returncode:
        raise Wrong(f"kubectl {args[0]} failed: {done.stderr[-500:]}")
    return done.stdout


def pods(name: str) -> list:
    return kubectl("get", "pods", "-l", f"app={name}", "-o", "name").split()


def scale(names: list, replicas: int) -> None:
    log(f"kubectl scale deployment {' '.join(names)} --replicas={replicas}")
    kubectl("scale", "deployment", *names, f"--replicas={replicas}")
    if replicas:
        for name in names:
            kubectl("rollout", "status", f"deployment/{name}", "--timeout=300s")
    else:
        until("the pods are gone", lambda: not any(pods(name) for name in names))


def survives(app: httpx.Client, scenario: str, hard: bool, while_stopped: bool) -> None:
    def shown(id: str) -> dict:
        return app.get(f"/agents/cases/{id}").raise_for_status().json()

    case = app.post("/agents/cases", json={"scenario": scenario}).raise_for_status().json()
    log(f"case {case['id']} ({case['title']}), model {case['model']}, engine {case['engine']}")
    check(case["engine"] == "temporal", "a Temporal workflow runs it")
    case = until("it waits for a person", lambda: (found := shown(case["id"]))["state"] != "running" and found)
    check(case["state"] == "waiting", f"it waits for a person to approve {(case['pending'] or {}).get('args')}")
    gone = {name: pods(name) for name in TOOK_PART}
    stopped = TOOK_PART if hard else TOOK_PART[:1]
    try:
        scale(stopped, 0)
        log(f"gone: {', '.join(pod for name in stopped for pod in gone[name])}")
        if hard:
            scale(["temporal"], 1)
            scale(["agents-api"], 1)
        time.sleep(5)
        now = shown(case["id"])
        check(now["state"] == "waiting" and now["pending"]["id"] == case["pending"]["id"] and now["steps"] == case["steps"],
              f"no worker runs, and the case still waits, with its {len(now['steps'])} steps")
        answer: dict = {}

        def approve() -> None:
            try:
                app.post(f"/agents/cases/{case['id']}/decision", json={"action_id": case["pending"]["id"], "approve": True}).raise_for_status()
            except Exception as error:
                answer["error"] = error

        deciding = threading.Thread(target=approve, daemon=True)
        if while_stopped:
            log("approving while no worker runs")
            deciding.start()
            time.sleep(5)
    finally:
        scale(["agents-worker"], 1)
    check(set(pods("agents-worker")).isdisjoint(gone["agents-worker"]), f"a new worker: {', '.join(pods('agents-worker'))}")
    if not while_stopped:
        log("approving")
        deciding.start()
    deciding.join(180)
    if "error" in answer:  # The page asks again by itself, and so do we
        log(f"the answer to the approval was lost ({type(answer['error']).__name__}). Looking at the case")
    case = until("the case ends", lambda: (found := shown(case["id"]))["state"] not in ("running", "waiting") and found)
    log(f"the case ended: {case['state']}, {case['outcome']}. “{case['summary']}”")
    used = [step["tool"] for step in case["steps"] if step["kind"] == "tool" and not step.get("refused")]
    check(used.count("add_code_match") == len(case["code_matches"]) == 1, "the approved change was made exactly once")
    check(used.count("replay_message") == 1, "the lab's message was replayed exactly once")
    check(case["confirmed"] is True, f"the record confirms it: {case['confirmation']['detail']}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("url")
    parser.add_argument("--hard", action="store_true", help="take Temporal and the API away too")
    parser.add_argument("--while-stopped", action="store_true", help="approve while no worker runs")
    parser.add_argument("--scenario", default="platelet-code", help="one that needs an approval")
    args = parser.parse_args()
    with httpx.Client(base_url=f"{args.url.rstrip('/')}/api", timeout=200) as app:
        try:
            check(app.post("/auth/login", json={"role": "admin"}).status_code == 200, "the app answers at its public address")
            survives(app, args.scenario, args.hard, args.while_stopped)
        except (Wrong, httpx.HTTPError) as error:
            log(f"FAILED: {error}")
            return 1
    log("PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
