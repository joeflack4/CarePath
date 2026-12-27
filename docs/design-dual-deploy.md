# Design: one codebase, two deployments

**Status:** built. **Tracks:** [#4](https://github.com/joeflack4/CarePath/issues/4)

CarePath runs in two shapes from the same code:

| | GCP Cloud Run | AWS EKS |
|---|---|---|
| Shape | One service: frontend, chat API and DB API together | Separate chat and DB services, page on S3, all behind one CloudFront address |
| Entry point | `service_combined.main:app` | `service_chat.main:app`, `service_db_api.main:app` |
| Chat to DB API | In process | HTTP inside the cluster |
| Data | In-memory, loaded from `data/synthetic/` at startup | MongoDB, in the cluster or outside |
| Cost when idle | About zero (scales to 0) | Always on; see [Budget first](deploy.md#budget-first) |
| Now | **On** | **Off** |

## The switches

[`deploy/targets.json`](../deploy/targets.json) is the only place a target is switched on or off.

| Change | What happens |
|---|---|
| `cloudrun.enabled: true`, merged to `main`, then `gh workflow run deploy.yml` | GitHub Actions tests, deploys and opens the service to the internet |
| `cloudrun.enabled: false`, merged to `main`, then `gh workflow run deploy.yml` | GitHub Actions closes the service to internet traffic. Nothing is deleted, so switching back on is one merge and one deploy |
| `aws.enabled: true` | `make aws-up` is allowed. It creates what `runs_on` says, pushes images and deploys |
| `aws.enabled: false` | `make aws-up`, `terraform plan` and `terraform apply` refuse to run. `make aws-down` still works |

The AWS switch **permits** a deployment; it doesn't start or stop one. There is no GitHub-to-AWS sign-in yet
([#5](https://github.com/joeflack4/CarePath/issues/5)), and creating or destroying a cluster that costs money should be a
deliberate command. To take a running AWS deployment down, run `make aws-down` as well as changing the switch.

`staging.enabled` and `uat.enabled` work like `cloudrun.enabled` for [the closed copies](deploy-cloudrun.md#staging).

## The two toggles

Beside its switch, each deployment has `runs_on`, with two independent choices. `scripts/targets.py` checks the file and
changes them (`make runs-on t=aws app=eks agents=cloudrun`). Unknown keys and values are refused.

| `runs_on.app` | `runs_on.agents` | App (page, APIs, data) | Agent's cases | How the two reach each other |
|---|---|---|---|---|
| `cloudrun` | `cloudrun` | Cloud Run | Agent service on Cloud Run | Cloud Run addresses |
| `cloudrun` | `aws` | Cloud Run | Temporal and Bedrock on EKS | `AWS_AGENTS_URL`, and the app's address as Terraform's `app_tools_url` |
| `eks` | `cloudrun` | EKS | Agent service on Cloud Run | `agent_service_url`, and `APP_ON_AWS_URL` |
| `eks` | `aws` | EKS | Temporal and Bedrock on EKS | Inside the cluster |

On AWS, only what somebody outside needs is public ([which paths](../infra/terraform/README.md#how-requests-get-in)).

`staging`, `uat` and `cloudrun` (the live site) may not use `eks` for the app. The `aws` deployment takes all four. A later
The third choice is the [data hub](design-data-hub.md), `runs_on.ingestion`: `cloudrun` or `eks`. It does something only while the deployment's
`ingestion.enabled` is true, as it is for staging and the live site. `make runs-on t=aws ingestion=eks` sets it.

| `ingestion` | With | How the app reaches the hub |
|---|---|---|
| `cloudrun` | the app on Cloud Run | The hub's Cloud Run address, which lets in only the app's Google identity |
| `eks` | the app on EKS, agents either way | Inside the cluster |
| `eks` | the app and the agents on Cloud Run | It doesn't: the hub is opened on one computer with `make aws-tunnel` |

`targets.py` and Terraform refuse the rest. Only `aws` may use `eks`. A later part gets a key and a Terraform module of its own.

CI ignores the switches. Both shapes are tested and built on every pull request, so the one that's off keeps working.

## Options considered

**Sharing code**

1. *A branch or folder per target.* Rejected: they drift apart.
2. *Run all three processes in one container behind nginx.* No code changes, but three processes to supervise in 512 MiB,
   slower cold starts, and a proxy config that only one target uses.
3. *App factories assembled differently per target.* **Chosen.** `service_chat` and `service_db_api` keep their routes and
   logic; `service_combined` only assembles them.

**How chat reaches the DB API**

1. *Direct function calls on Cloud Run, HTTP on EKS.* Two code paths, with different validation and errors.
2. *The same HTTP client with a different transport.* **Chosen.** `DataApiClient` always makes the same requests. On EKS they
   cross the network; on Cloud Run httpx hands them straight to the DB API app in the same process. Both targets
   use the same URLs, validation and error handling, and there is no network hop on Cloud Run.

**Data on Cloud Run**

1. *MongoDB Atlas.* Lasting, but needs a live cluster and a stored password.
2. *In-memory store behind the same interface.* **Chosen for now.** No accounts, secrets or cost. Chat history is lost when
   the service restarts, which includes after every quiet spell. Setting `DATA_STORE=mongo` and a `MONGODB_URI` secret
   switches to MongoDB without code changes.

**Docker images**

One `Dockerfile` with three targets (`db-api`, `chat-api`, `combined`) on a shared base. `combined` is last because
Cloud Run builds the final target. The local-model libraries (torch, llama.cpp) are an opt-in build argument, since the
default model is hosted.

**Terraform**

`infra/terraform/` is AWS only, and makes all of the AWS parts ([its guide](../infra/terraform/README.md)). Cloud Run has no Terraform: the service is one `gcloud run deploy` command in
`.github/workflows/deploy.yml`, using Google-side setup that is shared between projects. Terraform would add a state
bucket and wider permissions to manage a single resource.

## Protecting the public service

People sign in as a synthetic patient or the admin, and the server checks every request
([design-access.md](design-access.md)). There are no passwords, so anyone can be the admin. The public service therefore also
limits what any visitor can do:

- Callers may only use the configured model or `mock`, on both targets (`ALLOWED_LLM_MODES`).
- `/triage` has a per-visitor and a daily limit (`TRIAGE_MAX_PER_MINUTE`, `TRIAGE_MAX_PER_DAY`), and a maximum question length.
- The public DB API is read-only, apart from the features' own routes: signing in makes a session, one button sends synthetic lab messages made on the
  server, and the growth chart keeps short-lived sign-ins. None stores anything a caller writes, and all are capped.
- Only the chat service can write chat logs. The separate services on AWS share a service token for that, kept in SSM
  Parameter Store ([Secrets](deploy.md#secrets)), and won't start without it. On Cloud Run the token is made at each start and never leaves the process.
- Stored chat logs are capped, and the page tells visitors that others can see their questions.

This doesn't settle who may be the admin. See [#13](https://github.com/joeflack4/CarePath/issues/13).

## Where to add things

| Adding | Put it in |
|---|---|
| A self-contained feature (page, API, storage) | `features/`; see [adding-a-feature.md](adding-a-feature.md) |
| A chat feature or model | `service_chat/` |
| A data endpoint | `service_db_api/routers/`; add it to `READ_ROUTERS` in `service_db_api/app.py` and both targets get it |
| A data store | Implement `DataStore` in `service_db_api/db/base.py`; `tests/test_store.py` runs the same tests on each |
| A new service | Its own `create_app()`, a Docker target, Kubernetes resources, and a router include in `service_combined/app.py` |
| A limit, model or timeout, for every copy | `config.yaml` |
| A setting that differs for Cloud Run | `cloudrun.env` in `deploy/targets.json` |
| A setting for AWS | `aws.env` in `deploy/targets.json`, or the env maps in `infra/terraform/modules/app` and `modules/agents` |
| A secret for AWS | `deploy/aws-secrets.json`, then [Secrets](deploy.md#secrets) |
