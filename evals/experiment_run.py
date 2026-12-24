"""Run an experiment on a running copy of the app, such as the live site, and wait until it's finished.

    python evals/experiment_run.py --estimate --url https://jf4.dev/carepath     What it would cost. Starts nothing
    python evals/experiment_run.py --url http://localhost:8080                   A copy started with EXPERIMENT_OPEN=true
    gh workflow run experiments.yml -f experiment=chat-facts -f start=true       The live site

Only our workflow on GitHub can start a run on the live site, because each one costs money (carepath_common/github_proof.py). It
runs this script, which asks for one step after another. The app asks the questions, judges and saves.
"""
import argparse
import os
import sys
import time

import httpx


def percent(measure):
    if measure["rate"] is None:
        return "nothing to count"
    counted = measure["successes"] + measure["failures"]
    return (f"{measure['successes']} of {counted} ({measure['rate']:.0%}, likely {measure['low']:.0%} to {measure['high']:.0%})"
            + (f", {measure['not_judged']} not judged" if measure["not_judged"] else ""))


class Stopped(Exception):
    """A run can't start or go on. The message is fit to show. `status` is the app's answer, or None."""

    def __init__(self, message, status=None):
        super().__init__(message)
        self.status = status


class Unreachable(Stopped):
    """No sensible answer, as can happen for a moment during a deploy. Asking again may help."""


def proof(audience="carepath-experiments"):
    """GitHub's proof of which workflow this is. It lasts a few minutes, so there is a new one for each step."""
    if "ACTIONS_ID_TOKEN_REQUEST_URL" not in os.environ:
        return {}
    response = httpx.get(os.environ["ACTIONS_ID_TOKEN_REQUEST_URL"], params={"audience": audience}, timeout=30,
                         headers={"Authorization": f"Bearer {os.environ['ACTIONS_ID_TOKEN_REQUEST_TOKEN']}"})
    response.raise_for_status()
    return {"X-Workflow-Token": response.json()["value"]}


class App:
    """The app's API, signed in as the admin."""

    audience = "carepath-experiments"  # What GitHub's proof is made for

    def __init__(self, client, url):
        self._client = client
        try:
            home = client.get(url).url  # A short link leads to the app's own address
        except httpx.HTTPError as error:
            raise Unreachable(f"No answer ({type(error).__name__})") from error
        self._api = f"{home.scheme}://{home.netloc.decode()}/api"
        self._sign_in()

    def _sign_in(self):
        self._send("POST", "/auth/login", json={"role": "admin"})

    def _send(self, method, path, prove=False, **options):
        try:
            response = self._client.request(method, f"{self._api}{path}", headers=proof(self.audience) if prove else {}, **options)
        except httpx.HTTPError as error:
            raise Unreachable(f"No answer ({type(error).__name__})") from error
        if response.status_code >= 400:
            try:
                detail = response.json()["detail"]
            except (ValueError, KeyError, TypeError):
                detail = "no reason given"
            raise (Unreachable if response.status_code >= 500 else Stopped)(
                f"The app answered {response.status_code}: {detail}", response.status_code)
        return response.json()

    def _signed_in(self, *args, **options):
        try:
            return self._send(*args, **options)
        except Stopped as stopped:
            if stopped.status != 401:
                raise
        self._sign_in()  # A deploy forgets who was signed in
        return self._send(*args, **options)

    def get(self, path):
        return self._signed_in("GET", f"/experiments{path}")

    def start(self, experiment, part):
        run = self._signed_in("POST", "/experiments/runs", prove=True, json={"experiment": experiment, "part": part})
        print(f"Run {run['id']}, {run['sessions_planned']} questions, model {run['versions']['model']}")
        return run

    def finish(self, run):
        """Ask for one step after another until the run is finished. Raises Stopped if it can't go on."""
        waits = 0
        while run["state"] != "finished":
            before = run["sessions_done"] + run["sessions_failed"]
            try:
                step = self._signed_in("POST", f"/experiments/runs/{run['id']}/step", prove=True)
                run, problem = step["run"], step["problem"]
            except Unreachable as error:
                problem = str(error)
            done = run["sessions_done"] + run["sessions_failed"]
            print(f"  {done} of {run['sessions_planned']}, ${run['cost_usd']:.4f}")
            if problem or done == before:
                waits += 1
                if waits > 5 or "limit" in (problem or ""):
                    raise Stopped(f"{problem or 'No progress'} Go on later with --continue {run['id']}")
                time.sleep(20 if problem else 5)
            else:
                waits = 0
        return run


def show(run):
    for measure in run["measures"]:
        print(f"{measure['title']}: {percent(measure)}")
    print(f"{run['sessions_failed']} without an answer, ${run['cost_usd']:.4f}{' (estimated)' if run['cost_estimated'] else ''}, "
          f"{run['working_seconds']:.0f} s. {'Counted' if run['counted'] else run['why_not_counted']}")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--url", default="http://localhost:8080")
    parser.add_argument("--experiment", default="chat-facts")
    parser.add_argument("--part", help="needed if the experiment has several")
    parser.add_argument("--continue", dest="run", metavar="RUN_ID", help="go on with a run that was cut short")
    parser.add_argument("--estimate", action="store_true", help="only say what a run would cost")
    args = parser.parse_args()
    with httpx.Client(timeout=120, follow_redirects=True) as client:
        app = App(client, args.url)
        if args.run:
            run = app.get(f"/runs/{args.run}")["run"]
        else:
            status = app.get(f"/{args.experiment}")
            parts = {part["id"]: part for part in status["experiment"]["parts"]}
            part = args.part or next(iter(parts))
            if part not in parts or len(parts) > 1 and not args.part:
                sys.exit(f"Choose a part with --part: {', '.join(parts)}")
            limits = status["limits"]
            print(f"{args.experiment}, {part}: {parts[part]['sessions']} questions to {status['model']}, about "
                  f"${parts[part]['expected_usd']:.4f}. ${limits['left_today_usd']:.4f} of ${limits['daily_usd']:.2f} is left for today")
            if args.estimate:
                return
            run = app.start(args.experiment, part)
        show(app.finish(run))


if __name__ == "__main__":
    try:
        main()
    except Stopped as stopped:
        sys.exit(str(stopped))
