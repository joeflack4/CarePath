#!/usr/bin/env python3
"""
Check that staging or UAT uses its own database, and that UAT shows what was copied, without depending on exact numbers.

  GATE_PASSWORD=... python scripts/check_own_database.py URL RUNS     # RUNS: how many experiment runs were copied
"""
import os
import sys

import httpx


def main():
    url, runs = sys.argv[1].rstrip("/"), int(sys.argv[2] or 0)
    with httpx.Client(timeout=60, auth=("carepath", os.environ["GATE_PASSWORD"].strip())) as client:
        client.post(f"{url}/api/auth/login", json={"role": "admin"}).raise_for_status()
        response = client.get(f"{url}/api/experiments")
        response.raise_for_status()
    found = response.json()
    if not found["survives_restart"]:  # The app starts without its database, and then keeps things in memory
        print("::error::It runs without its database")
        return 1
    shown = sum(item["runs"] for item in found["items"])
    if runs and not shown:
        print("::error::Experiment runs were copied, but none is shown")
        return 1
    print(f"It uses its database, and shows {shown} experiment runs")
    return 0


if __name__ == "__main__":
    sys.exit(main())
