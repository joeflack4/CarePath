# Deployment Guide (AWS)

> **AWS is switched off, and nothing described here has been run against AWS yet.** The Terraform and the scripts are checked
> with mock providers only. The live demo runs on Cloud Run: see [deploy-cloudrun.md](deploy-cloudrun.md).

Terraform makes all of the AWS parts, from nothing, and `make aws-down` removes them.

1. [Prerequisites](#prerequisites)
2. [Budget first](#budget-first)
3. [Secrets](#secrets)
4. [Choose what runs where](#choose-what-runs-where)
5. [Up](#up)
6. [Check](#check)
7. [Down](#down)
8. [Leftovers](#leftovers)
9. [When something fails](#when-something-fails)

## Prerequisites

- AWS CLI v2 with an SSO profile that may make these things, Terraform 1.11 or newer, Docker, kubectl, Node.js 24, Python 3.11.
- In `.env` (from `.env.example`):

```bash
DEPLOY_AWS_REGION=us-east-1
DEPLOY_AWS_PROFILE=your-sso-profile
DEPLOY_AWS_ACCOUNT_ID=             # The one account that may be changed. Never commit it
DEPLOY_ADMIN_CIDR=203.0.113.7/32   # Your address (curl -s https://checkip.amazonaws.com). Only it reaches the cluster's API
```

  `make aws-up`, `aws-plan`, `aws-down` and `aws-budget` stop without a profile and an account id, and Terraform refuses any
  other account. The shell and the command line win over `.env`: `make aws-up DEPLOY_AWS_REGION=us-east-1`. Terraform's own
  plans and Docker's pushes show the account id on screen; `make aws-status` hides it.
- With the agents or the data hub on AWS in another region than `us-east-1`, put that region's
  [RDS root certificates](https://truststore.pki.rds.amazonaws.com) into `infra/terraform/modules/agents/` first.
  `DEPLOY_ADMIN_CIDR` can be `admin_cidrs` in `terraform.tfvars` instead. It has no default, and `0.0.0.0/0` is refused.
- The Terraform state's S3 bucket: copy `infra/terraform/envs/demo/backend.hcl.example` to `backend.hcl` and fill it in.
- Amazon Bedrock: the deployment uses Amazon Nova 2 Lite (`global.amazon.nova-2-lite-v1:0`), which needs no Marketplace
  subscription. Claude Haiku 5.5 (`bedrock_model` in `terraform.tfvars`) needs one, and an AWS account whose registration is
  finished.
- Sign in: `make aws-login`.

## Budget first

A monthly budget for the whole account, with email at 25, 50, 80 and 100% spent and at 100% forecast. Apply it once and leave
it. It alerts and stops nothing. Its state is a local file, and the email address is never committed.

```bash
make aws-budget limit=50 email=you@example.com
```

While everything is up, expect about $0.27 an hour ($200 a month) in `us-east-1`, plus the model and traffic: the EKS control
plane ($0.10), one t3.large node, one NAT gateway, the load balancer, the database and public addresses. These are estimates:
check the pricing pages. With the data hub on EKS, add a second t3.large and a second small database, about $0.10 an hour more
(estimate, not checked against the pricing pages).

## Secrets

The services' secrets are `SecureString` parameters in **SSM Parameter Store**, standard tier, encrypted with the account's
own `aws/ssm` key. That costs nothing to keep. The list is [`deploy/aws-secrets.json`](../deploy/aws-secrets.json): names
only, never values.

| Secret | Read by | How it's made |
|---|---|---|
| `SERVICE_TOKEN` | `db-api`, `chat-api` | at random |
| `AGENTS_APP_KEY`, `AGENTS_PASS_KEY` (the app calls them `AGENT_SERVICE_...`) | `db-api`, `agents-api`, `agents-worker` | at random |
| `MONGODB_PASSWORD` | the MongoDB pod | at random |
| `MONGODB_URI` | `db-api` | from the password; by hand for an outside database |
| `POSTGRES_PWD` | Temporal, and Terraform to make the database | at random |
| `HF_API_TOKEN` | `chat-api` | by hand. Only if the app is on EKS and its model isn't `mock` |
| `HUB_APP_KEY` | `db-api`, `hub` | at random. These and the next, only with the data hub on EKS |
| `HUB_DB_PASSWORD`, `AIRFLOW_DB_PASSWORD` | the hub, Airflow, and the job that makes their databases | at random |
| `HUB_AIRFLOW_JWT_SECRET`, `HUB_AIRFLOW_PASSWORD` | Airflow | at random |
| `INGESTION_DB_PASSWORD` | the job that makes the databases, and Terraform | at random |

Each workload has a Kubernetes service account, tied by
[EKS Pod Identity](https://docs.aws.amazon.com/eks/latest/userguide/pod-identities.html) to a role that reads its own
parameters and no others. Before it starts, an init container reads them into files in memory. No value is in a manifest, a
Kubernetes Secret or Terraform's state.

```bash
make aws-secrets                     # Makes the random ones that are missing. make aws-up does it too
make aws-secret name=HF_API_TOKEN    # Asks for it, without showing it. Also to change one
make aws-secrets-check               # Which are there, never their values
```

A value goes to the AWS CLI through standard input, so it's not in the arguments or your shell history. Which secrets are
needed follows [the choice](#choose-what-runs-where), so make the choice first.

A running service reads its secrets only when a pod starts: `make k8s-restart-db-api`, `-chat`, `-agents` or `-hub`. After a new
`SERVICE_TOKEN` or agent key, restart both sides at once. A new database password also needs the database told:
MongoDB keeps the password it was created with (easiest: `make aws-down`, `make aws-up`), and for Temporal's database raise
`database_password_version` and apply.

## Choose what runs where

Two independent choices, in `deploy/targets.json` (`aws.runs_on`):

| `app` | `agents` | On AWS |
|---|---|---|
| `eks` | `aws` | Everything: page, APIs, MongoDB, Temporal, the agent (as committed) |
| `eks` | `cloudrun` | Page, APIs, MongoDB. The agent service is on Cloud Run |
| `cloudrun` | `aws` | Temporal and the agent. The app is on Cloud Run |
| `cloudrun` | `cloudrun` | Nothing |

```bash
make runs-on t=aws app=eks agents=aws
make target-on t=aws     # The switch. While it's off, plan and apply refuse
```

Change a choice from AWS back to Cloud Run only after `make aws-down`.

### The data hub

The [data hub](design-data-hub.md) is a third choice, and it has a switch of its own, off at first:

```bash
make runs-on t=aws ingestion=eks     # Then set aws.ingestion.enabled to true in deploy/targets.json
```

It's allowed with the app on EKS (agents either way), or alone, with the app and the agents both on Cloud Run. On AWS it is Kafka with a 5 GiB disk, Airflow's
four parts and the hub's API as pods, and an RDS `db.t4g.micro` with one database for the hub and one for Airflow. Nothing of it is public. There are two nodes,
or three at most (`node_desired_size`, `node_max_size` in `terraform.tfvars` change that). Run `make aws-down` as usual: it removes the hub's disk and database
too.

`make aws-tunnel` opens the hub's API at http://localhost:8010, also when it's alone on AWS. It asks for the key:

```bash
export HUB_URL=http://localhost:8010
export HUB_APP_KEY="$(aws ssm get-parameter --name /carepath/demo/shared/HUB_APP_KEY --with-decryption --query Parameter.Value --output text)"
make run-combined                    # The app on this computer, with the hub on AWS
```

For the in-cluster database, nothing more is needed. For an outside one, such as Atlas, add `"mongodb": "external"` to the
`aws` deployment and put `MONGODB_URI` by hand.

### Without a public address

The public address is CloudFront's, and AWS refuses it to an account that isn't verified ("Your account must be verified before
you can add new CloudFront resources"). AWS Support does that. Until then, `make aws-up public=0` makes everything else, and
nothing is reachable from the internet. `make frontend-build` and `make aws-tunnel` then open the app at http://localhost:8090
and Temporal's page at http://localhost:8233, on this computer only. The mixed choices below need the public address.

### The mixed choices

The Cloud Run side of the `aws` deployment (`carepath-demo-aws`, `carepath-demo-aws-agents`) is deployed by hand with
`scripts/cloudrun.sh`, which needs `PROJECT_ID`, `PROJECT_NUMBER`, `REGION`, `RUNTIME_SA` and `BUILDER_SA`
([deploy-cloudrun.md](deploy-cloudrun.md)). In Google it needs, besides what is there for the live site:

| What | Read by |
|---|---|
| Service account `carepath-demo-agents-runtime` (the agent service runs as it) | |
| Secret `carepath-demo-agents-app-key` | agent service, app |
| Secret `carepath-demo-agents-pass-key` | agent service, app |
| Secret `carepath-demo-hf-api-token` | agent service, app |

```bash
make aws-secrets                                       # The keys are made on AWS
PROJECT_ID=... RUNTIME_SA=... make aws-google-setup    # Safe to run again
```

It makes what's missing, copies the two keys through standard input, asks for the Hugging Face token if Google doesn't have
it, and lets the two service accounts read the three secrets. The agent service runs without a database, so this copy has no
help assistant, and its cases are lost when it restarts.

A Cloud Run service's address is known before it exists: `https://SERVICE-PROJECT_NUMBER.REGION.run.app`.

- **App on Cloud Run, agents on AWS:** set `APP_ON_CLOUDRUN_URL=https://carepath-demo-aws-...run.app` in `.env`,
  `make aws-up`, then `AWS_AGENTS_URL=<the aws_agents_url output> scripts/cloudrun.sh deploy aws`.
- **App on EKS, agents on Cloud Run:** set `AGENTS_ON_CLOUDRUN_URL=https://carepath-demo-aws-agents-...run.app` in `.env`,
  `make aws-up`, then `APP_ON_AWS_URL=<the app_on_aws_url output> scripts/cloudrun.sh agents aws`.

For a live or UAT target with `agents: aws`, set the repository variable `AWS_AGENTS_URL` for the Deploy workflow.

To let the Cloud Run side call Bedrock with no stored AWS key, set `google_to_bedrock_service_account_id` (the Google
account's numeric unique id) in `terraform.tfvars`, and give the role in the output to the service as `BEDROCK_ROLE_ARN`.

## Up

```bash
make aws-up          # Asks before it starts, and Terraform asks before each apply
make aws-up yes=1    # Asks nothing
```

It initializes Terraform, makes the random secrets, checks them, makes the image registries, builds and pushes the images
(tagged with the commit), applies everything, uploads the page and shows the status. Run it again to roll out a change.
Allow 30 to 45 minutes the first time: the cluster, the database and CloudFront are slow.

## Check

```bash
make aws-status                 # The address (url) and the pods
curl https://ADDRESS/api/health          # With the app on AWS
curl https://ADDRESS/agents-service/api/ready   # With the agents on AWS and the app on Cloud Run
```

Then open the address, sign in and run a case. To see Temporal's page, which has no address of its own:
`kubectl port-forward -n carepath-demo svc/temporal-ui 8080`.

## Down

```bash
make aws-down         # or: make aws-down yes=1
```

It works with the switch off. It removes everything that Terraform made, **with both databases and their data** (there are no
backups, by design). Do it before removing the secrets: Terraform reads the database password while it works. Then:

```bash
make aws-secrets-remove   # Optional: the parameters cost nothing
```

The budget and the state bucket stay.

## Leftovers

```bash
make aws-leftovers
```

It lists what is left in the region by service, marks what carries CarePath's tags or name, hides account ids, writes
`infra/terraform/leftovers.txt` and fails if something of CarePath's that costs money is left, or if it couldn't check. Run it
after every `make aws-down`. Some things take a few minutes to go. Also look at the next day's bill.

## When something fails

- **Pod in `Init:Error`:** `kubectl logs POD -c read-secrets -n carepath-demo` names the parameter. `AccessDeniedException`
  usually means the pod was made before its role reached the cluster: restart it.
- **Temporal restarts at first:** expected until the `temporal-schema` job has finished.
- **The hub or Airflow restarts at first:** expected until the `ingestion-db-init` and `airflow-migrate` jobs have finished.
- **`make aws-down` can't delete the VPC or a subnet:** AWS removes CloudFront's and the network plugin's interfaces after a
  delay. Wait some minutes and run it again.
- **Quota for instances:** set `node_capacity_type = "SPOT"` in `terraform.tfvars`.
- **State lock left behind:** `terraform force-unlock LOCK_ID` in `infra/terraform/envs/demo`.

See also [Infrastructure Operations](infra.md), [Infrastructure Guide](../infra/terraform/README.md) and
[the agent on AWS](design-agent-on-aws.md).
