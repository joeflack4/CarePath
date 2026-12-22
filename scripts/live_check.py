#!/usr/bin/env python3
"""
Ask a running copy of the app one real question, as a synthetic patient. Fails if there's no answer.

  python scripts/live_check.py https://jf4.dev/carepath
  python scripts/live_check.py URL --tries 2 --wait 300   # fail only if a second try, minutes later, fails too

One question costs about $0.00006 and counts towards that copy's daily limit. Needs httpx.
"""
import argparse
import os
import sys
import time

import httpx

MRN = "P000123"  # A synthetic patient of the sample data
QUESTION = "What medications am I taking?"


def ask(url: str, model: str) -> str:
    """One question. Returns what to say about the answer, or raises RuntimeError with what went wrong."""
    password = os.environ.get("GATE_PASSWORD", "").strip()  # For a copy that is behind one
    auth = ("carepath", password) if password else None
    with httpx.Client(timeout=60, follow_redirects=True, auth=auth) as client:
        home = str(client.get(url).url)  # A short link leads to the app's own address
        api = home.split("#")[0].split("?")[0].rstrip("/") + "/api"
        signed_in = client.post(f"{api}/auth/login", json={"role": "patient", "mrn": MRN})
        if signed_in.status_code != 200:
            raise RuntimeError(f"Could not sign in: {signed_in.status_code} {signed_in.text[:200]}")
        start = time.monotonic()
        response = client.post(f"{api}/triage", json={"patient_mrn": MRN, "query": QUESTION})
        seconds = time.monotonic() - start
    if response.status_code == 503 and "assistant is busy" in response.text:
        raise RuntimeError("The app is up, but no model provider answered")
    if response.status_code != 200:
        raise RuntimeError(f"The chat failed: {response.status_code} {response.text[:200]}")
    answer = response.json()
    if not answer.get("response", "").strip():
        raise RuntimeError("The answer was empty")
    if model != "any" and answer.get("llm_mode") != model:
        raise RuntimeError(f"Answered in '{answer.get('llm_mode')}' mode, not '{model}'")
    return (f"Asked: {QUESTION}\nAnswered in {seconds:.1f} s by the {answer.get('llm_mode')} model "
            f"({len(answer['response'])} characters)")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("url", help="where the app is, such as https://jf4.dev/carepath")
    parser.add_argument("--model", default="hosted", help="the mode that must answer, or 'any'")
    parser.add_argument("--tries", type=int, default=1)
    parser.add_argument("--wait", type=float, default=60, help="seconds between tries")
    args = parser.parse_args()

    for attempt in range(1, args.tries + 1):
        try:
            print(ask(args.url, args.model), flush=True)
            return 0
        except (RuntimeError, httpx.HTTPError, ValueError) as error:
            print(f"Try {attempt} of {args.tries}: {error or type(error).__name__}", flush=True)
        if attempt < args.tries:
            time.sleep(args.wait)
    print("::error::The live chat did not answer. Where to look: docs/deploy-cloudrun.md, 'When the live check fails'")
    return 1


if __name__ == "__main__":
    sys.exit(main())
