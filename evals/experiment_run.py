"""Run an experiment on a running copy of the app, such as the live site, and wait until it's finished.

    python evals/experiment_run.py --estimate --url https://jf4.dev/carepath     What it would cost. Starts nothing
    python evals/experiment_run.py --url http://localhost:8080                   A copy started with EXPERIMENT_OPEN=true
    gh workflow run experiments.yml -f experiment=chat-facts -f start=true       The live site

Only our workflow on GitHub can start a run on the live site, because each one costs money (features/experiments/proof.py). It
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


def answer(response):
    if response.status_code >= 400:
        try:
            detail = response.json()["detail"]
        except (ValueError, KeyError):
            detail = "no reason given"
        sys.exit(f"The app answered {response.status_code}: {detail}")
    return response.json()


def proof():
    """GitHub's proof of which workflow this is. It lasts a few minutes, so there is a new one for each step."""
    if "ACTIONS_ID_TOKEN_REQUEST_URL" not in os.environ:
        return {}
    response = httpx.get(os.environ["ACTIONS_ID_TOKEN_REQUEST_URL"], params={"audience": "carepath-experiments"}, timeout=30,
                         headers={"Authorization": f"Bearer {os.environ['ACTIONS_ID_TOKEN_REQUEST_TOKEN']}"})
    response.raise_for_status()
    return {"X-Workflow-Token": response.json()["value"]}


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--url", default="http://localhost:8080")
    parser.add_argument("--experiment", default="chat-facts")
    parser.add_argument("--part", help="needed if the experiment has several")
    parser.add_argument("--continue", dest="run", metavar="RUN_ID", help="go on with a run that was cut short")
    parser.add_argument("--estimate", action="store_true", help="only say what a run would cost")
    args = parser.parse_args()
    with httpx.Client(timeout=120, follow_redirects=True) as client:
        home = client.get(args.url).url  # A short link leads to the app's own address
        api = f"{home.scheme}://{home.netloc.decode()}/api"
        answer(client.post(f"{api}/auth/login", json={"role": "admin"}))
        if args.run:
            run = answer(client.get(f"{api}/experiments/runs/{args.run}"))["run"]
        else:
            status = answer(client.get(f"{api}/experiments/{args.experiment}"))
            parts = {part["id"]: part for part in status["experiment"]["parts"]}
            part = args.part or next(iter(parts))
            if part not in parts or len(parts) > 1 and not args.part:
                sys.exit(f"Choose a part with --part: {', '.join(parts)}")
            limits = status["limits"]
            print(f"{args.experiment}, {part}: {parts[part]['sessions']} questions to {status['model']}, about "
                  f"${parts[part]['expected_usd']:.4f}. ${limits['left_today_usd']:.4f} of ${limits['daily_usd']:.2f} is left for today")
            if args.estimate:
                return
            run = answer(client.post(f"{api}/experiments/runs", json={"experiment": args.experiment, "part": part}, headers=proof()))
        print(f"Run {run['id']}, {run['sessions_planned']} questions, model {run['versions']['model']}")
        waits = 0
        while run["state"] != "finished":
            before = run["sessions_done"] + run["sessions_failed"]
            step = answer(client.post(f"{api}/experiments/runs/{run['id']}/step", headers=proof()))
            run, done = step["run"], step["run"]["sessions_done"] + step["run"]["sessions_failed"]
            print(f"  {done} of {run['sessions_planned']}, ${run['cost_usd']:.4f}")
            if step["problem"] or done == before:
                waits += 1
                if waits > 5 or "limit" in (step["problem"] or ""):
                    sys.exit(f"{step['problem'] or 'No progress'} Go on later with --continue {run['id']}")
                time.sleep(20 if step["problem"] else 5)
            else:
                waits = 0
    for measure in run["measures"]:
        print(f"{measure['title']}: {percent(measure)}")
    print(f"{run['sessions_failed']} without an answer, ${run['cost_usd']:.4f}{' (estimated)' if run['cost_estimated'] else ''}, "
          f"{run['working_seconds']:.0f} s. {'Counted' if run['counted'] else run['why_not_counted']}")


if __name__ == "__main__":
    main()
