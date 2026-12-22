#!/usr/bin/env python3
"""
Check a copy of the app that is behind a password: closed without it, open with it.

  GATE_PASSWORD=... python scripts/check_gate.py URL staging

The password is read from the environment, so that it isn't on a command line. Needs httpx.
"""
import os
import sys

import httpx

# The page, a file of it, and APIs of each kind. None of them may answer without the password
CLOSED = ("/", "/index.html", "/logo.svg", "/api/health", "/api/openapi.json", "/api/auth/options",
          "/api/patients", "/api/fhir/.well-known/smart-configuration", "/api/nope")


def problems(client: httpx.Client, url: str, password: str, label: str) -> list[str]:
    found = []
    for path in CLOSED:
        status = client.get(url + path).status_code
        if status != 401:
            found.append(f"{path} answered {status} without the password, not 401")
    auth = ("carepath", password)
    health = client.get(f"{url}/api/health", auth=auth)
    if health.status_code != 200:
        found.append(f"/api/health answered {health.status_code} with the password")
    page = client.get(f"{url}/", auth=auth)
    if page.status_code != 200 or "synthetic data" not in page.text:
        found.append(f"The page did not load with the password ({page.status_code})")
    elif f">{label.title()}<" not in page.text or "noindex" not in page.headers.get("x-robots-tag", ""):
        found.append(f"The page is not labelled {label.title()} and hidden from search engines")
    return found


def main():
    url, label, password = sys.argv[1].rstrip("/"), sys.argv[2], os.environ["GATE_PASSWORD"].strip()
    with httpx.Client(timeout=60) as client:
        found = problems(client, url, password, label)
    for problem in found:
        print(f"::error::{problem}")
    if not found:
        print(f"{url} is closed without the password, and opens with it")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
