# Design: the agent on AWS

**Tracks:** [#80](https://github.com/joeflack4/CarePath/issues/80). **Status:** see [What was deployed](#what-was-deployed).

The clinic service agent ([design-agents.md](design-agents.md)) can run on AWS as well: Amazon Bedrock is a second provider of its model, and a
Temporal workflow runs each case, so a case that waits for a person survives a restart. Terraform sets it all up. It's off by default, and the
live site doesn't use it.

## Two independent choices

Each deployment in [`deploy/targets.json`](../deploy/targets.json) has a `runs_on` with two settings:

| Setting | `cloudrun` (simple) | The other choice |
|---|---|---|
| `runs_on.app`: the pages, chat and data | One Cloud Run service, with Neon | `eks`: separate services on AWS EKS, with MongoDB |
| `runs_on.agents`: what runs the agent's cases | The agent service on Cloud Run, with a Hugging Face model | `aws`: Temporal on EKS, with a Bedrock model |

All four combinations are accepted. Terraform makes the network and the cluster if at least one of the two is on AWS, and only the parts that were chosen.
A later service, such as data ingestion, gets a third key beside these two and a Terraform module of its own.

## How the choice stays small

The app already hands its cases to an agent service over HTTP (`features/agents/service_client.py`): it starts a run, reads it, passes on a decision,
and stops it. The service calls the app's tools back with signed passes. `service_agents/` is a second service with **the same API**. So the app doesn't
know which of the two it talks to, and the choice is an address and two keys.

```
              app (Cloud Run or EKS)                             agents on AWS (EKS)
 ┌──────────────────────────────────────────┐     ┌──────────────────────────────────────────┐
 │ page, chat, data, switches, approvals    │     │ agents-api ── start, signal ──▶ Temporal │
 │ ServiceRunner ───── POST /v1/runs ───────┼────▶│     ▲                          │  │      │
 │ /agent-tools ◀──── signed pass ──────────┼─────┼── agents-worker ◀── tasks ─────┘  ▼      │
 └──────────────────────────────────────────┘     │     │                     Postgres (RDS) │
                                                  │     └── Converse ──▶ Amazon Bedrock      │
                                                  └──────────────────────────────────────────┘
```

## The workflow

One workflow for each case: ask the model, apply the rules, use a tool, and again. A step that needs a person waits inside the workflow, with a time limit.

- **What survives:** Temporal keeps every step in Postgres. If the worker stops, the case stays where it is. When a worker is back, it goes on from there.
- **An approval is a signal.** It names the exact action. One for another action, or a second one, changes nothing.
- **Repeats are safe.** Temporal may run a step twice. Each change carries a key made of the run and the change, and the app makes each change of a case once.
- **Rules run outside the model,** as in the other loops: switched-off tools, evidence before a person is asked, and the record is checked before "fixed" is accepted.

## Bedrock

- **Model:** Amazon Nova 2 Lite (`global.amazon.nova-2-lite-v1:0`), at $0.30 for a million tokens in and $2.50 out (AWS price list, 2026-12-26). It supports tools and can be
  made to use one. `BEDROCK_MODEL` changes it. Claude Haiku 5.5 (`global.anthropic.claude-haiku-5-5`, $0.10 and $0.50) is in the code too and was our first choice, but it needs an
  AWS Marketplace subscription, which AWS refused for the account we used. So it has been tried only with stand-ins.
- **No stored AWS keys.** On EKS the worker's pod has a role that may call this one model. From Cloud Run, the service's Google identity is exchanged for a role for an hour.
- **`AGENT_MODEL_PROVIDER`** (`huggingface` or `bedrock`) is the switch, for every loop.

### The same cases on both

`evals/agent_runs.py`, 2026-12-26: 25 cases, five times each, on version 2 of the agent (the live one), from one computer. The runs are in `evals/results/`.

| | Hugging Face: DeepSeek V4.1 Flash (Fireworks) | Bedrock: Nova 2 Lite |
|---|---|---|
| Right endings | 125 of 125 | 119 of 125 |
| Said "fixed" when it wasn't | 0 | 0 |
| Median time for a case | 5.9 s | 6.4 s |
| Cost for a case | $0.0005 | $0.0051 |

Nova's six wrong endings were all cases that it had fixed or could have, but handed to a person. So the live app stays on Hugging Face: it was right more often, for a tenth of the cost.
`python evals/compare_providers.py evals/results/agent-runs-huggingface-2026-12-26.json evals/results/agent-runs-bedrock.json` gives the whole table, with version 1.

## Why not AgentCore

AgentCore hosts agents and gives them sessions, memory, a gateway for tools, and identity. We left it out:

- What this agent needs is to wait for a person, for days if it must, and then go on with one exact change. Temporal keeps every step of that. AgentCore Runtime hosts the process that runs an
  agent: by default it stops an idle session after 15 minutes and any after 8 hours, and saving where a case was would still be our work.
- Its tools already have signed passes, a check of the patient and a rule for each. A gateway would be a second place for the same rules.
- It would be a third way to run one agent, to build, test and pay for, and nothing else here would use it.

It would be worth another look for an agent that isn't a fixed loop, such as one that runs code or browses, or if many agents had to share tools.

## Network and secrets

- **One address with HTTPS:** CloudFront. It reaches the services through a private load balancer, so nothing in the cluster has a public address. The page and the APIs share the address, so
  sign-in works with a cookie, as on Cloud Run.
- **Temporal** has no public address and can be reached only by the agent's own pods.
- **Secrets** are in SSM Parameter Store, and each service's role reads only its own ([deploy.md](deploy.md#secrets)). None is in Terraform's state.

## What was deployed

On 2026-12-27, for a few hours, with synthetic data only. **It isn't running now.** The live site was not changed.

| App | Agents | |
|---|---|---|
| Cloud Run | Cloud Run | The live site, as before |
| EKS | AWS | **Deployed and tested**, then taken down |
| Cloud Run | AWS | Not deployed. Terraform's plan for it is tested with stand-ins |
| EKS | Cloud Run | Not deployed. The same |

The two mixed ones need a public address on AWS, so that the parts can reach each other. AWS refused CloudFront to the account we used, until its support team
verifies it. So the app on EKS was opened through a private tunnel (`make aws-up public=0`, `make aws-tunnel`), and CloudFront is the one part of the setup that has never run.

**What was checked, for real:**

- The app's pages, the chat, and cases run by Temporal with Nova 2 Lite on Bedrock.
- The restart: [the log](evidence/restart-test-eks-2026-12-27.txt). The worker was taken away while a case waited, and then the worker, Temporal and the API together. The case went on waiting,
  and after the approval the change was made once. It also works if the approval comes while no worker runs.
- The load balancer reaches the app, and has no public address. The chat's pod can't reach Temporal, MongoDB or the agents. The secrets aren't in Terraform's state.
- From Cloud Run, with no stored AWS key: a separate, closed copy of the app fixed a case with the model on Bedrock, by its Google identity.
- From nothing to running with one command, and back to nothing with another: see [the evidence](evidence/aws-up-and-down-2026-12-27.md).

**What the first deployment found** that `validate`, the plans and the tests had not: AWS refuses an apostrophe in a security group's description; a log group of an earlier CarePath
had the name that Terraform wanted; and a `depends_on` on a whole module put off reading CloudFront's policies, which broke its plan. All three are fixed.
