#!/usr/bin/env python3
"""
Check a copy of the app that is behind a password: closed without it, open with it.

  GATE_PASSWORD=... python scripts/check_gate.py URL staging
  python scripts/check_gate.py URL --closed     # only that it's closed. Needs no password

The password is read from the environment, so that it isn't on a command line. Needs httpx.
"""
import os
import sys

import httpx

# The page, a file of it, and APIs of each kind. None of them may answer without the password
CLOSED = ("/", "/index.html", "/logo.svg", "/api/health", "/api/openapi.json", "/api/auth/options",
          "/api/patients", "/api/fhir/.well-known/smart-configuration", "/api/nope")


def open_paths(client: httpx.Client, url: str) -> list[str]:
    found = []
    for path in CLOSED:
        status = client.get(url + path).status_code
        if status != 401:
            found.append(f"{path} answered {status} without the password, not 401")
    return found


def problems(client: httpx.Client, url: str, password: str, label: str) -> list[str]:
    found = open_paths(client, url)
    shown = "UAT" if label == "uat" else label.title()
    auth = ("carepath", password)
    health = client.get(f"{url}/api/health", auth=auth)
    if health.status_code != 200:
        found.append(f"/api/health answered {health.status_code} with the password")
    page = client.get(f"{url}/", auth=auth)
    if page.status_code != 200 or "synthetic data" not in page.text:
        found.append(f"The page did not load with the password ({page.status_code})")
    elif f">{shown}<" not in page.text or "noindex" not in page.headers.get("x-robots-tag", ""):
        found.append(f"The page is not labelled {shown} and hidden from search engines")
    return found


def main():
    url, label = sys.argv[1].rstrip("/"), sys.argv[2]
    with httpx.Client(timeout=60) as client:
        found = open_paths(client, url) if label == "--closed" else \
            problems(client, url, os.environ["GATE_PASSWORD"].strip(), label)
    for problem in found:
        print(f"::error::{problem}")
    if not found:
        print(f"{url} is closed without the password" + ("" if label == "--closed" else ", and opens with it"))
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
