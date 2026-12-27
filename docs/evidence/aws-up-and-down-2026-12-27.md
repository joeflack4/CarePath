# AWS, up and down: 2026-12-27

The app on EKS and the agents on AWS, in us-east-1, without a public address (`public=0`). Times are UTC. The commit was `a9f9c7a`.

| | Command | Result | Took |
|---|---|---|---|
| 05:45 | `make aws-up yes=1 public=0`, from an empty state | 6 and then 119 resources added, no errors | 18 minutes |
| 06:02 | `scripts/live_check.py`, `scripts/restart_test_cluster.py` | Passed. Both of the load balancer's targets healthy | 1 minute |
| 06:04 | `make aws-down yes=1` | 125 resources destroyed, state empty | 13 minutes |
| 06:18 | `make aws-secrets-remove yes=1` | The 7 parameters deleted | |

It was up once before, for the first tests and the recording (04:43 to 05:45), in three steps because of the problems in
[the design](../design-agent-on-aws.md#what-was-deployed). That one was destroyed too: 123 resources in 14 minutes.

## What was left

`make aws-leftovers`, after it. It looks for EKS clusters, EC2 instances, disks and snapshots, NAT gateways, addresses, network interfaces, load balancers, target groups,
databases and their snapshots, image registries, CloudFront distributions and private connections, log groups, buckets, secrets and parameters:

- **Of this setup: nothing.**
- One log group of an earlier CarePath cluster, from 2025. This Terraform didn't make it, so it was left alone. It costs a few cents a month.
- Things of other projects in the same account, which aren't listed here.

## Cost

About 1.6 hours at about $0.29 an hour, and about $1.30 for the model on Bedrock, most of it for the 250 evaluation runs: **under $2, by our own count.** AWS's own number comes a day later.
