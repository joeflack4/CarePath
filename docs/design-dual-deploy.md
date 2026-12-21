# Design: one codebase, two deployments

**Status:** built. **Tracks:** [#4](https://github.com/joeflack4/CarePath/issues/4)

CarePath runs in two shapes from the same code:

| | GCP Cloud Run | AWS EKS |
|---|---|---|
| Shape | One service: frontend, chat API and DB API together | Separate chat and DB services, frontend on S3 (CloudFront optional) |
| Entry point | `service_combined.main:app` | `service_chat.main:app`, `service_db_api.main:app` |
| Chat to DB API | In process | HTTP inside the cluster |
| Apps (Node) | Started by the Python process | Their own service, behind the DB API |
| Data | In-memory, loaded from `data/synthetic/` at startup | MongoDB |
| Cost when idle | About zero (scales to 0) | Always on; see [costs.md](../notes/notes/costs/costs.md) |
| Now | **On** | **Off** |

## The switches

[`deploy/targets.json`](../deploy/targets.json) is the only place a target is switched on or off.

| Change | What happens |
|---|---|
| `cloudrun.enabled: true`, merged to `main` | GitHub Actions tests, deploys and opens the service to the internet |
| `cloudrun.enabled: false`, merged to `main` | GitHub Actions closes the service to internet traffic. Nothing is deleted, so switching back on is one merge |
| `aws.enabled: true` | `make aws-up` is allowed. It creates the infrastructure, pushes images and deploys |
| `aws.enabled: false` | `make aws-up`, `terraform plan` and `terraform apply` refuse to run. `make aws-down` still works |

The AWS switch **permits** a deployment; it doesn't start or stop one. There is no GitHub-to-AWS sign-in yet
([#5](https://github.com/joeflack4/CarePath/issues/5)), and creating or destroying a cluster that costs money should be a
deliberate command. To take a running AWS deployment down, run `make aws-down` as well as changing the switch.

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

One `Dockerfile` with four targets (`db-api`, `chat-api`, `apps`, `combined`). `combined` is last because
Cloud Run builds the final target. The local-model libraries (torch, llama.cpp) are an opt-in build argument, since the
default model is hosted.

**Apps in another language**

The [growth chart and lab feed](apps.md) are finished TypeScript apps.

1. *Rewrite them in Python.* One language, but it repeats finished, tested work.
2. *A process manager or nginx in the container.* Another thing to configure, used by only one target.
3. *Python starts one Node process and passes requests to it.* **Chosen.** The apps change little, and Node can fail without
   taking CarePath down. The price is a second runtime: a larger image and more memory.

**Terraform**

`infra/terraform/` is AWS only. Cloud Run has no Terraform: the service is one `gcloud run deploy` command in
`.github/workflows/deploy.yml`, using Google-side setup that is shared between projects. Terraform would add a state
bucket and wider permissions to manage a single resource.

## Protecting the public service

There is no sign-in, so the public service limits what anonymous callers can do:

- Callers may only use the configured model or `mock`, on both targets (`ALLOWED_LLM_MODES`).
- `/triage` has a per-visitor and a daily limit (`TRIAGE_MAX_PER_MINUTE`, `TRIAGE_MAX_PER_DAY`), and a maximum question length.
- The public DB API is read-only. Only the chat service can write chat logs.
- Stored chat logs are capped, and the page tells visitors that others can see their questions.

This is not access control. See [#13](https://github.com/joeflack4/CarePath/issues/13).

## Where to add things

| Adding | Put it in |
|---|---|
| A self-contained feature (page, API, storage) | `features/`; see [adding-a-feature.md](adding-a-feature.md) |
| A finished app, in TypeScript | `apps/`; see [apps.md](apps.md) |
| A chat feature or model | `service_chat/` |
| A data endpoint | `service_db_api/routers/`; add it to `READ_ROUTERS` in `service_db_api/app.py` and both targets get it |
| A data store | Implement `DataStore` in `service_db_api/db/base.py`; `tests/test_store.py` runs the same tests on each |
| A new service | Its own `create_app()`, a Docker target, Kubernetes resources, and a router include in `service_combined/app.py` |
| A setting for Cloud Run | `cloudrun.env` in `deploy/targets.json` |
| A setting for AWS | The config map in `infra/terraform/modules/app/main.tf` |
