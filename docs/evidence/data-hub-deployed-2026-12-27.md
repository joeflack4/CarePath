# The data hub, deployed both ways: 2026-12-27

Times are UTC. Synthetic data only. [Video, 5 minutes](https://www.youtube.com/watch?v=e--fvrvwLzg)

## AWS EKS

The app, the agents and the data hub together in us-east-1, without a public address: `runs_on` was `eks`, `aws` and `eks`.

| | What | Result | Took |
|---|---|---|---|
| 08:27 | `make aws-up`, from an empty state | 10 and then 168 resources added, no errors | 20 minutes |
| | `scripts/hub_check.py` | [21 of 21](data-hub-eks-2026-12-27.txt), a file loaded in 26 to 33 seconds | |
| | Lighter probes for Airflow, and the check again | 21 of 21, a file loaded in about 15 seconds, no restarts | |
| | Who can reach whom, tried from the pods | Only the app's pod and the hub's own reach the hub. The chat's and the agents' pods reach neither the hub, Kafka nor Airflow | |
| | Terraform's state, searched for six of the secrets | None is in it | |
| 09:37 | `make aws-down` | 178 resources destroyed, state empty | 21 minutes |
| 09:59 | `make aws-secrets-remove`, `make aws-leftovers` | The 12 parameters deleted. **Of this setup, nothing is left** | |

A first try, minutes earlier, went to the wrong region, stopped at one of Terraform's own checks, and was removed too. Both regions were looked at afterwards.
Two log groups from an earlier CarePath cluster, of 2025, were left alone, as were other projects' things.

**Cost:** about 1.5 hours at about $0.38 an hour: **under $1, by our own count.** AWS's own number comes a day later.

## Google Cloud Run

Deployed by the Deploy workflow to staging and to the live site, and it stays.

- **It starts** in 35 to 60 seconds: 35 at a deploy, 57 for a visitor's first call after a pause. Cloud Run refuses requests that wait longer than some 10 to 20 seconds for it,
  so the app sends those again.
- **On staging and on the live site,** in a browser: files of all three kinds loaded, a claim that a dbt test rejected was fixed and replayed. On both, the same file again was
  marked duplicate. On the live site, an uploaded CSV file too, with one bad row rejected.
- **Closed:** asked from outside, the hub's own address answers 403.
- **Not here:** HL7 over MLLP, since Cloud Run takes HTTP only.

## What deploying it changed

- Cloud Run couldn't import Airflow's own image, and Cloud Build couldn't unpack it. Airflow is now installed on `python:3.12-slim`.
- Kafka listened only on `localhost`, which Cloud Run's startup probe can't reach.
- On EKS, each of Airflow's probes started a whole Airflow process. They timed out, and the triggerer was restarted. They now ask the API server.
