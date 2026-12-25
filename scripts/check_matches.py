"""Have a running copy of the app check its code matches again. .github/workflows/match-check.yml runs this once a day.

    gh workflow run match-check.yml      The live site, by hand

Only that workflow can start the check: GitHub signs a token that says which workflow this is (carepath_common/github_proof.py).
Running it twice does no harm. Only counts are printed, because the log of a run is public.
"""
import argparse
import sys
import time
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from evals.experiment_run import App, Stopped, Unreachable  # noqa: E402

TRIES = 3


class Checks(App):
    audience = "carepath-match-check"

    def check(self):
        return self._signed_in("POST", "/agents/match-checks", prove=True)


def show(counts):
    return "\n".join([
        f"Matches checked: {counts['checked']}",
        f"- look wrong, and are in the queue: {counts['looks_wrong']}",
        f"- no problem found: {counts['no_problem_found']}",
        f"- no result in the record comes from them: {counts['no_result']}",
        f"Cases left for later, because they haven't ended: {counts['still_open']}",
        f"Cases left for the next run, for lack of time: {counts['left']}",
        f"Cases that could not be checked: {counts['failed']}, and {counts['failed_before']} that failed before",
        *([] if counts["survives_restart"] else ["The app keeps its cases in memory now, so earlier ones are lost."]),
    ])


def broken(counts):
    """
    Should the run fail, so that GitHub emails the owner? A case that fails on every run is reported as new only once, and then
    only warned about. But several that fail while none gets through look like the check itself being broken.
    """
    return bool(counts["failed"]) or (counts["failed_before"] > 1 and not counts["checked"])


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--url", required=True)
    url = parser.parse_args().url
    with httpx.Client(timeout=120, follow_redirects=True) as client:
        for attempt in range(TRIES):
            try:
                counts = Checks(client, url).check()
                break
            except Unreachable as error:  # The app may be waking up, or being deployed
                if attempt == TRIES - 1:
                    sys.exit(str(error))
                time.sleep(20)
            except Stopped as error:
                sys.exit(str(error))
    print(show(counts))
    if broken(counts):
        sys.exit(1)
    if counts["failed_before"]:
        print(f"::warning::{counts['failed_before']} case(s) still can't be checked. The app's log says why")


if __name__ == "__main__":
    main()
