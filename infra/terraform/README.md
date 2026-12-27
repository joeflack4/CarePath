# CarePath Infrastructure

Terraform for CarePath on AWS. How to use it: [docs/deploy.md](../../docs/deploy.md). **Nothing of it has been applied yet**;
it's checked with mock providers.

## Roots

| Folder | What |
|---|---|
| `envs/demo` | The deployment. State in S3 (`backend.hcl`) |
| `envs/budget` | A monthly budget with email alerts. Local state. Apply it first |

What `envs/demo` makes follows `aws.runs_on` in [`deploy/targets.json`](../../deploy/targets.json) (variables `app_runs_on`
and `agents_run_on` override it, for tests). Both on Cloud Run: nothing.

## Modules

| Module | When | What |
|---|---|---|
| `network` | either on AWS | VPC, one NAT gateway |
| `eks` | either | Cluster 1.36 (standard support only), one t3.large, audit log for 7 days, network policies, metrics |
| `front_door` | either | CloudFront, one private connection to one internal load balancer (ALB), the page's private bucket |
| `ecr` | either | A registry for each image that runs |
| `app` | app `eks` | db-api, chat-api, MongoDB in the cluster (or an outside one) |
| `agents` | agents `aws` | Temporal, its Postgres on RDS, agents-api and agents-worker, who may call the model |
| `workloads` | used by the two above | Every pod: hardened the same way, secrets the same way |
| `db_password` | agents | Reads the database password, without keeping it |
| `google_to_bedrock` | optional | A role that one Google service account may take, to call the model |

## How requests get in

```
browser -> CloudFront (HTTPS) -> internal ALB (port 80) -> a node's port -> pod
```

Each service is its own CloudFront origin over the one private connection, marked with the header `X-Carepath-Service`; the
ALB picks the service by it, and answers 404 without it. Only what somebody outside needs is published:

| Path | Goes to | When |
|---|---|---|
| `/api/triage*`, `/api/llm-modes` | chat-api, `/api` taken off | app on EKS |
| `/api/*` | db-api, `/api` taken off. `/api/agent-tools` and `/api/agent-model` are always 404 | app on EKS |
| `/fhir/*`, `/growth-chart/*` | db-api | app on EKS |
| `/agent-tools/*`, `/agent-model/*` | db-api | app on EKS, agents on Cloud Run |
| `/agents-service/*` | agents-api, that part taken off | agents on AWS, app on Cloud Run |
| anything else | the page in S3, or 404 without the app | |

With both on AWS, neither the agent service nor the agents' way back into the app is public. The functions in
`modules/front_door/functions/` also delete `X-Service-Token`, so that it can't be tried from outside.

The ALB accepts only CloudFront's address list, and the nodes only the ALB. It leaves `X-Forwarded-For` as CloudFront made it.
It overwrites `X-Forwarded-Proto`, so the app is told its HTTPS address (`APP_URL`), and its cookies are Secure.

**Database certificates:** the Temporal server and the schema job check RDS's certificate and name against
`modules/agents/<region>-bundle.pem` (Amazon's public roots). Only `us-east-1` is committed.

## Tests

```bash
cd envs/demo && terraform init -backend=false && terraform test
cd ../budget && terraform init -backend=false && terraform test
```

The tests never reach AWS. Mock providers can't stand in for an ephemeral resource before Terraform 1.17, so the module that
reads the password is stood in for, and the provider `aws.parameters` in the tests is real with made-up keys.
