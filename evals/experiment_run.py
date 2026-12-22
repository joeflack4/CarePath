"""Run an experiment on a running copy of the app, such as the live site, and wait until it's finished.

    python evals/experiment_run.py --url https://jf4.dev/carepath --experiment chat-facts
    python evals/experiment_run.py --url https://jf4.dev/carepath --continue RUN_ID

It signs in as the admin and asks for one step after another, as the page does. The app asks the questions, judges and saves,
so no key is needed here. A run costs real money on the live site, and the app has a limit for each day.
"""
import argparse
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


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--url", default="http://localhost:8080")
    parser.add_argument("--experiment", default="chat-facts")
    parser.add_argument("--part", help="needed if the experiment has several")
    parser.add_argument("--continue", dest="run", metavar="RUN_ID", help="go on with a run that was cut short")
    args = parser.parse_args()
    with httpx.Client(timeout=120, follow_redirects=True) as client:
        home = client.get(args.url).url  # A short link leads to the app's own address
        api = f"{home.scheme}://{home.netloc.decode()}/api"
        answer(client.post(f"{api}/auth/login", json={"role": "admin"}))
        if args.run:
            run = answer(client.get(f"{api}/experiments/runs/{args.run}"))["run"]
        else:
            parts = [part["id"] for part in answer(client.get(f"{api}/experiments/{args.experiment}"))["experiment"]["parts"]]
            part = args.part or parts[0]
            if len(parts) > 1 and not args.part:
                sys.exit(f"Choose a part with --part: {', '.join(parts)}")
            run = answer(client.post(f"{api}/experiments/runs", json={
                "experiment": args.experiment, "part": part, "started_by": "script"}))
        print(f"Run {run['id']}, {run['sessions_planned']} questions, model {run['versions']['model']}")
        waits = 0
        while run["state"] != "finished":
            before = run["sessions_done"] + run["sessions_failed"]
            step = answer(client.post(f"{api}/experiments/runs/{run['id']}/step"))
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
