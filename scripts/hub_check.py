#!/usr/bin/env python3
"""
Checks a running data hub from end to end, over its HTTP API, and prints what it saw for each thing:
a file of each kind in its Kafka topic, the DAG runs done, a dbt test that fails on a bad row, a rejected record fixed
and replayed, and the same file sent twice but stored once.

    python scripts/hub_check.py [--url http://127.0.0.1:8010]

The key is HUB_APP_KEY. For a hub on this computer it may be left out: then it's the one of docker-compose.hub.yml.
Everything goes into a new workspace, so it can run against a hub that's in use. Exit code 1 if anything is wrong.
Only the standard library is needed.
"""
import argparse
import json
import os
import secrets
import sys
import time
import urllib.error
import urllib.request
from urllib.parse import urlsplit

LOCAL_KEY = "local-only-not-a-secret-0123456789"
TOPICS = {"hl7": "intake.hl7", "eligibility": "intake.eligibility", "claim": "intake.claims"}
DAGS = {"hl7": "hl7_results", "eligibility": "eligibility", "claim": "claims"}
FINAL = ("loaded", "rejected", "duplicate")
TYPO, FIXED = "MRN1OO3", "MRN1003"  # The patient that the sample with mistakes misspells: letters for zeros
UNKNOWN_PATIENT = "claim_has_a_known_patient"


class Hub:
    def __init__(self, url: str, key: str):
        self.url = url.rstrip("/")
        self.headers = {"Authorization": f"Bearer {key}", "X-Workspace": secrets.token_hex(16), "X-User": "hub_check",
                        "Content-Type": "application/json"}

    def call(self, path: str, body: dict = None):
        data = None if body is None else json.dumps(body).encode()
        request = urllib.request.Request(self.url + path, data=data, headers=self.headers)
        try:
            with urllib.request.urlopen(request, timeout=60) as answer:
                return json.load(answer)
        except urllib.error.HTTPError as error:
            raise RuntimeError(f"{path}: {error.code} {error.read(200).decode(errors='replace')}") from None
        except OSError as error:
            raise ConnectionError(f"{self.url}{path}: {error}") from None

    def records(self, ids: list = None) -> list:
        found = self.call("/v1/records?limit=200")["records"]
        by_id = {record["id"]: record for record in found}
        return found if ids is None else [by_id[one] for one in ids]


class Check:
    def __init__(self, timeout: float):
        self.timeout, self.failed = timeout, 0

    def that(self, truth: bool, words: str, evidence: str = "") -> bool:
        self.failed += not truth
        print(f"{'PASS' if truth else 'FAIL'}  {words}" + (f"\n      {evidence}" if evidence else ""), flush=True)
        return bool(truth)

    def until(self, ask, done, every: float = 1.0):
        """Ask until the answer will do, or time is up. Gives the last answer."""
        end = time.monotonic() + self.timeout
        while True:
            answer = ask()
            if done(answer) or time.monotonic() > end:
                return answer
            time.sleep(every)


def statuses(records: list) -> str:
    counted = {}
    for record in records:
        counted[record["status"]] = counted.get(record["status"], 0) + 1
    return ", ".join(f"{number} {status}" for status, number in sorted(counted.items())) or "none"


def send(hub: Hub, check: Check, name: str, text: str):
    """Send a file and wait until each of its records has ended somewhere. Gives the records and how long it took."""
    started = time.monotonic()
    sent = hub.call("/v1/files", {"name": name, "text": text})
    records = check.until(lambda: hub.records(sent["records"]), lambda found: all(r["status"] in FINAL for r in found))
    return sent, records, time.monotonic() - started


def done_runs(hub: Hub, check: Check, ids: set) -> list:
    """Wait for these runs to end, and give them."""
    ask = lambda: [run for run in hub.call("/v1/overview")["runs"] if run["id"] in ids]  # noqa: E731
    return check.until(ask, lambda runs: len(runs) == len(ids) and all(run["status"] != "running" for run in runs))


def data_checks_run(hub: Hub, check: Check, before: set) -> dict:
    """Wait for a data_checks run that wasn't there before and has ended."""
    def ask():
        runs = hub.call("/v1/overview")["runs"]
        return next((run for run in runs if run["dag"] == "data_checks" and run["id"] not in before and run["status"] != "running"), {})

    return check.until(ask, bool)


def known_runs(hub: Hub) -> set:
    return {run["id"] for run in hub.call("/v1/overview")["runs"]}


def main() -> None:
    parser = argparse.ArgumentParser(description="Check a running data hub from end to end")
    parser.add_argument("--url", default="http://127.0.0.1:8010")
    parser.add_argument("--timeout", type=float, default=300, help="The longest wait for anything, in seconds")
    chosen = parser.parse_args()
    local = urlsplit(chosen.url).hostname in ("localhost", "127.0.0.1", "::1")
    key = os.environ.get("HUB_APP_KEY") or (LOCAL_KEY if local else "")
    if not key:
        sys.exit("Set HUB_APP_KEY")
    hub, check = Hub(chosen.url, key), Check(chosen.timeout)

    def parts():
        try:
            return hub.call("/api/ready")
        except ConnectionError:  # Not started yet
            return {"hub": False}

    ready = check.until(parts, lambda found: all(found.values()))
    if not check.that(all(ready.values()), "The hub, its database, Kafka and Airflow are ready", json.dumps(ready)):
        sys.exit(1)

    # One good file of each kind
    files = {}
    for kind in ("eligibility", "claim", "hl7"):
        before = known_runs(hub)
        sample = hub.call(f"/v1/samples/{kind}/good")
        sent, records, took = send(hub, check, sample["name"], sample["text"])
        files[kind] = sample
        check.that(sent["kind"] == kind and all(r["status"] == "loaded" for r in records),
                   f"{sample['name']}: told to be {sent['kind']}, {len(records)} records loaded in {took:.1f} s", statuses(records))

        messages = hub.call(f"/v1/topics/{TOPICS[kind]}/messages?limit=50")["messages"]
        seen = {m["record_id"]: f"{m['partition']}:{m['offset']}" for m in messages}
        check.that(all(one in seen for one in sent["records"]), f"Each of them was in the Kafka topic {TOPICS[kind]}",
                   f"partition:offset {', '.join(seen.get(one, 'missing') for one in sent['records'])}")

        runs = done_runs(hub, check, {r["run_id"] for r in records})
        check.that(bool(runs) and all(r["dag"] == DAGS[kind] and r["status"] == "success" for r in runs),
                   f"The DAG {DAGS[kind]} ran them to the end",
                   "; ".join(f"{r['id']} {r['status']} {r['counts']}" for r in runs) or "no run found")
        checked = data_checks_run(hub, check, before)
        check.that(checked.get("status") == "success", f"data_checks ran after the {kind} load", f"{checked.get('id')} {checked.get('counts')}")

    # A claim of a patient nobody has: only a test that looks across records can tell
    name, text = "claim-mistakes.x12", hub.call("/v1/samples/claim/mistakes")["text"]
    sent, records, _ = send(hub, check, name, text)
    found = check.until(
        lambda: [r for r in hub.records(sent["records"]) if r["rejected_by"] == "dbt"],
        lambda rejected: any(reason["where"] == UNKNOWN_PATIENT for r in rejected for reason in r["reasons"]))
    bad = next((r for r in found if any(reason["where"] == UNKNOWN_PATIENT for reason in r["reasons"])), None)
    if check.that(bad is not None, "A dbt test failed on a claim with an unknown patient, and the claim was taken out",
                  bad and f"{bad['summary']}: rejected_by dbt, {[r['text'] for r in bad['reasons']]}"):
        run = done_runs(hub, check, {bad["run_id"]})
        check.that(bool(run) and run[0]["status"] == "success", "After the quarantine the tests passed, and that run succeeded",
                   f"{bad['run_id']}: {run[0]['counts'] if run else 'not found'}")
        others = hub.records([one for one in sent["records"] if one != bad["id"]])
        check.that(all(r["rejected_by"] != "dbt" for r in others), "The file's other claims weren't touched by dbt",
                   "; ".join(f"{r['status']} {r['rejected_by'] or ''}".strip() for r in others))

        # Fixed and sent again
        whole = hub.call(f"/v1/records/{bad['id']}")
        check.that(TYPO in whole["raw"], f"The rejected claim's text has the typo {TYPO}")
        before = known_runs(hub)
        new = hub.call(f"/v1/records/{bad['id']}/replay", {"raw": whole["raw"].replace(TYPO, FIXED)})["id"]
        again = check.until(lambda: hub.call(f"/v1/records/{new}"), lambda r: r["status"] in FINAL)
        data_checks_run(hub, check, before)
        again, old = hub.call(f"/v1/records/{new}"), hub.call(f"/v1/records/{bad['id']}")
        check.that(again["status"] == "loaded" and old["status"] == "replayed" and again["attempt"] == 2,
                   "Replayed with the right number, it's loaded, and stays loaded after the tests",
                   f"old: {old['status']}; new: {again['status']}, attempt {again['attempt']}, "
                   f"history {[event['what'] for event in again['events']]}")

    # The same files once more
    for kind, sample in files.items():
        loaded_before = sum(r["status"] == "loaded" for r in hub.records())
        sent, records, _ = send(hub, check, sample["name"], sample["text"])
        loaded_after = sum(r["status"] == "loaded" for r in hub.records())
        check.that(all(r["status"] == "duplicate" for r in records) and loaded_after == loaded_before,
                   f"{sample['name']} sent a second time is not stored twice",
                   f"{statuses(records)}; loaded records {loaded_before} before, {loaded_after} after")

    print(f"\n{'All checks passed' if not check.failed else f'{check.failed} checks failed'}")
    sys.exit(1 if check.failed else 0)


if __name__ == "__main__":
    try:
        main()
    except (ConnectionError, RuntimeError) as error:
        sys.exit(f"FAIL  {error}")
