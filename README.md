# CarePath AI

An AI assistant backend that helps patients understand their health history and upcoming care.

**Live demo:** https://jf4.dev/carepath, where it's called AI Powered Health Record App (synthetic data only; the first visit after a quiet spell takes
a few seconds longer)

![Signing in as a synthetic patient and looking round](docs/media/pr/claude/portal-signin-layout-ff069b/1-patient.gif)

## User documentation

The [user guide](docs/user-guide/README.md) explains every page of the app and what you can do on it, as a patient and as
the admin. There is nothing to install and no password: open https://jf4.dev/carepath and pick who to be.

Every patient is made up, and nothing in the app is medical advice. Please don't type in real health information.

| Page | What it's for |
|---|---|
| [Signing in and out](docs/user-guide/signing-in.md) | Come in as a patient or as the admin, switch, and leave |
| [Home](docs/user-guide/home.md) | One patient's record on one page: key numbers, growth, lab results and a timeline |
| [Chat](docs/user-guide/chat.md) | Ask the AI assistant about the record, and look back at earlier questions |
| [Labs](docs/user-guide/labs.md) | Watch lab messages arrive, and see which were turned away and why |
| [Charts](docs/user-guide/charts.md) | A child's height, weight and BMI on a large growth chart |
| [Inbox](docs/user-guide/inbox.md) | Messages about new results, inside the app only |
| [Agents](docs/user-guide/agents.md) | Admin only: an AI agent finds missing lab results, and the record shows whether it really did |
| [Help](docs/user-guide/help.md) | A robot that answers questions about using the app, and this guide inside the app |

**Patient or admin?** A patient sees only their own record. The admin can open any patient's, with
[the patient dropdown](docs/user-guide/admin.md#choosing-a-patient) at the right of the tabs. Everything that only the admin has is
listed in [What the admin can do](docs/user-guide/admin.md).

## Dev docs

### Overview

CarePath AI is a multi-service healthcare demo built with Python and FastAPI, demonstrating:
- **Data API** backed by MongoDB, or by memory for the demo, for healthcare data (patients, encounters, claims, documents)
- **AI chat service** with RAG (Retrieval Augmented Generation) capabilities
- **LLM integration** with DeepSeek V4.1 Flash hosted by Hugging Face, or models run locally
- **An AI agent with tools** that fixes missing lab results with a person's approval, checked against the record and measured on recorded runs
- **Mock LLM mode** for testing and development. Questions about labs and growth get fixed wording filled in from the record
- **One patient record** in FHIR R4, shared by a pediatric growth chart (SMART on FHIR) and an HL7 v2 lab feed
- **Search by meaning** in documents and visit notes, with Postgres and pgvector, and a small model run locally. Built, and off ([design](docs/design-search.md))
- **Tools over MCP** that let the model look up what the prompt leaves out, such as older results and visit notes. Built, and off ([design](docs/design-tools.md))
- **Demo sign-in** as a synthetic patient or the admin, with access checked on the server for every request
- **A help assistant** that answers questions about using the app from the user guide, with links to its sources, and helps the admin draft replies ([design](docs/help-assistant.md))
- **Tracing with OpenTelemetry**: the steps of each question and how long they took, without what identifies a patient
- **Logs without patient details:** record numbers, contact details, questions and answers stay out of them. It's a demo, not a claim of HIPAA compliance

### Architecture

One codebase, two deployments. Each has an on/off switch in [`deploy/targets.json`](deploy/targets.json):

```
GCP Cloud Run (on): one service             AWS EKS (off): separate services

┌─ service_combined ───────────┐            frontend_chat (S3)
│  frontend_chat   /           │               │          │
│  service_chat    /api/triage │               ▼          ▼
│       │ in process           │        service_chat ──▶ service_db_api ──▶ MongoDB
│       ▼                      │           :8002   HTTP     :8001
│  service_db_api  /api/...    │
│       ▼                      │
│  in-memory synthetic data    │
└──────────────────────────────┘
```

`service_combined` only assembles the other parts, so both deployments run the same code. CI tests and builds both,
even while one is off. See the [design](docs/design-dual-deploy.md) for the reasons and for where to add things.

```bash
make targets                  # Which deployments are on
make target-off t=cloudrun    # Switch one off or on (t=aws or t=cloudrun), then merge to main and deploy
```

### Quick start

Needs Python 3.11+ and Node 22+. No database, accounts or keys:

```bash
source env/python_venv/bin/activate
make install-dev
make frontend-install
make run-combined   # http://localhost:8080. Uses mock mode unless you have a .env or set DEFAULT_LLM_MODE
```

#### The data hub

Kafka, Airflow, dbt and Postgres in Docker, about 2 GB of memory. The key is the local one in `docker-compose.hub.yml`:

```bash
make hub-up       # The hub on port 8010, Airflow's page on 8011
make hub-check    # Sends files, breaks one, fixes and replays it, and checks each step
HUB_URL=http://localhost:8010 HUB_APP_KEY=local-only-not-a-secret-0123456789 make run-combined   # Then: admin, "Data hub"
make hub-down
```

#### Running the services separately

This is the AWS shape, with MongoDB. With Docker, `docker compose up --build` starts it. Without:

```bash
cp .env.example .env     # Then set MONGODB_URI and HF_API_TOKEN
make load-synthetic      # Loads data/synthetic/ into MongoDB
make run-db-api          # Terminal 1, port 8001
make run-chat            # Terminal 2, port 8002
make frontend-dev        # Terminal 3
```

### Testing

```bash
make test        # Python: APIs, data stores and both deployment shapes
make test-e2e    # Browser: needs "make run-combined" running in mock mode
```

`make test` also covers MongoDB when `TEST_MONGODB_URI` is set, as it is in CI. Before the first `make test-e2e`, run
`cd frontend_chat && npx playwright install chromium`.

The browser tests ask more in a minute than one visitor may, so start the app for them as CI does:
`TRIAGE_MAX_PER_MINUTE=100 CHAT_MAX_PER_HOUR=0 LOGIN_MAX_PER_MINUTE=600 AGENT_CASES_PER_MINUTE=100 make run-combined`.

### Project structure

```
config.yaml            Limits, money caps, models and timeouts (see Configuration)
deploy/targets.json    On/off switch and settings for each deployment
service_chat/          Chat API: /triage, LLM clients, prompt building, limits
service_db_api/        Data API: patients, encounters, claims, documents, chat logs
  db/                  Data stores: MongoDB, Postgres and memory, behind one interface
service_combined/      Everything as one service, for Cloud Run
service_hub/           The data hub: files through Kafka, Airflow and dbt into FHIR and Postgres (see docs/design-data-hub.md)
service_guidelines/    The guideline search: LangGraph, pgvector and MCP over public documents (see docs/design-guidelines.md)
service_agents/        The agent service for AWS: a Temporal workflow runs each case (see docs/design-agent-on-aws.md)
features/              Self-contained features (see docs/adding-a-feature.md)
  patient_record/      The shared FHIR record, and the patient page's API
  lab_feed/            HL7 v2 messages over MLLP, into the record
  fhir_server/         The record as read-only FHIR R4, behind a small SMART authorization server
  growth_chart/        A SMART app that reads the record and draws CDC growth curves
  data_hub/            The Data hub page's API, which passes calls on to service_hub/
  guidelines/          The Guidelines page's API, which passes calls on to service_guidelines/
  agents/              The clinic service agent, lab review, their rules, and the recorded runs
  inbox/               A patient's messages, and passing a request on to the clinic
carepath_common/       Web setup shared by the services
evals/                 Tests of real models (tool calling, the agent's recorded runs) and of the rate limits
frontend_chat/         React frontend and browser tests
data/synthetic/        Synthetic data
infra/terraform/       AWS infrastructure
Dockerfile             All images: db-api, chat-api, agents, combined
tests/                 Python tests
```

### Configuration

The limits, money caps, model names and timeouts are in [`config.yaml`](config.yaml). Everything else is listed here too.

| Where | What it's for | How a change takes effect |
|---|---|---|
| [`config.yaml`](config.yaml) | Settings somebody may want to tune: limits, money caps, models, timeouts | Merge to `main`, then deploy (`gh workflow run deploy.yml`). Locally, restart the app |
| [`deploy/targets.json`](deploy/targets.json) | What differs between the copies (live site `cloudrun`, `staging`, `uat`, `aws`), their on/off switches, and the **names** of their secrets | Merge to `main`, then deploy |
| `.env` (from [`.env.example`](.env.example)) | Your own computer. Never committed, never deployed | Restart the app |
| Google Secret Manager | The values of the secrets: model tokens, database addresses, passwords | See [deploy-cloudrun.md](docs/deploy-cloudrun.md#the-live-model) and [`scripts/set_secrets.py`](scripts/set_secrets.py). A new value is picked up when a copy starts again, so deploy |
| AWS SSM Parameter Store | The values of the AWS services' secrets, listed in [`deploy/aws-secrets.json`](deploy/aws-secrets.json) | `make aws-secret`, then restart the service: [Secrets](docs/deploy.md#secrets) |
| [`agent-metrics.yaml`](agent-metrics.yaml) | What counts as good enough, by measure. Only Joe changes an approved number | Merge to `main`. The weekly round reads it from there |
| [`.github/workflows`](.github/workflows) | Schedules (UTC): [weekly experiments](.github/workflows/experiments.yml) Monday 00:17, [database backup](.github/workflows/backup.yml) nightly at 08:41, [code match check](.github/workflows/match-check.yml) daily at 09:23, [live check](.github/workflows/live-check.yml) daily at 13:17 | Merge to `main` |

**Which one wins,** for a setting of the app, strongest first:

1. An environment variable. On a deployed copy, that's its `env` and `secrets` in `deploy/targets.json`. On AWS, the
   [Terraform config map](infra/terraform/modules/app/main.tf), which also sets the chat's model, timeout, tokens and temperature.
   Secrets there are files, not variables, and rank after `.env` ([Secrets](docs/deploy.md#secrets))
2. `.env`, in the folder the app is started from
3. `config.yaml`
4. The default in the code, for settings that aren't in `config.yaml`

#### The settings people ask about

Raising a limit or a money cap can cost money: **ask Joe first.**

| Setting | Now | What it does |
|---|---|---|
| `TRIAGE_MAX_PER_DAY` | `500` | Chat questions a day, all visitors together. UAT has 50 and staging no limit |
| `TRIAGE_MAX_PER_MINUTE` | `10` | Chat questions a minute, for each client address. Staging has 120 |
| `CHAT_MAX_PER_HOUR` | `20` | Questions an hour for each account. Staging has no limit |
| `CHAT_BLOCK_HOURS` | `1,2,6,24` | How long an account is blocked for going over, the first time, the second and so on. Then it's paused |
| `EXPERIMENT_DAILY_USD` | `0.05` | What all experiment runs may cost in a day |
| `EXPERIMENT_WEEKLY_MAX_USD` | `0.03` | What one weekly round may cost |
| `AGENT_CASES_PER_DAY` | `100` | Agent cases a day. UAT has 20 |
| `AGENT_REVIEWS_PER_DAY` | `200` | New lab results a day that a model explains. UAT has 20 |
| `HF_CHAT_MODEL` | `deepseek-ai/DeepSeek-V4.1-Flash-1214:fireworks-ai` | The model that answers the chat |
| `AGENT_MODEL_PROVIDER` | `huggingface` | Who runs the agents' model: `huggingface`, or `bedrock` (Amazon), which needs an AWS identity and no token |
| `BEDROCK_MODEL` | `global.amazon.nova-2-lite-v1:0` | The agents' model with `bedrock` |
| `BEDROCK_REGION` | `us-east-1` | Where Bedrock is asked |

#### Changing a setting

To let the live site answer 600 questions a day, once Joe agrees:

1. In `config.yaml`, set `TRIAGE_MAX_PER_DAY: 600`, and the value in the table above (a test compares them).
2. Merge to `main`, then deploy: `gh workflow run deploy.yml`. UAT keeps its own 50, from `deploy/targets.json`.

On your own computer, a line such as `TRIAGE_MAX_PER_DAY=600` in `.env` is enough.

#### Settings outside config.yaml

These depend on where a copy runs, or decide who gets in. Each is an environment variable, and most are explained in `.env.example`.

| For | Settings |
|---|---|
| Model and search | `BEDROCK_ROLE_ARN` (only for Bedrock from Cloud Run: the AWS role that the service's Google identity is exchanged for), `DEFAULT_LLM_MODE`, `ALLOWED_LLM_MODES`, `LLM_BACKEND`, `MODEL_CACHE_DIR`, `GGUF_N_THREADS`, `ENABLE_VECTOR_CONTEXT` (off everywhere; `VECTOR_TOP_K` and `VECTOR_TIMEOUT_SECONDS` are in `config.yaml`), `ENABLE_CHAT_TOOLS` (off everywhere; `CHAT_TOOL_MAX_STEPS`, `CHAT_TOOL_MAX_CALLS`, `CHAT_TOOL_SECONDS`, `CHAT_TOOL_ATTEMPT_SECONDS`, `CHAT_TOOL_RESULT_CHARACTERS` and `CHAT_TOOL_MAX_COST_USD` are in `config.yaml`) |
| Data | `DATA_STORE`, `SYNTHETIC_DATA_DIR`, `MONGODB_DB_NAME`, `MONGODB_SEED_IF_EMPTY`, `MONGODB_REFRESH_DAYS`, `MONGODB_CHAT_LOG_DAYS`, `FALL_BACK_TO_MEMORY` |
| Addresses and ports | `APP_URL`, `AGENT_SERVICE_URL`, `HUB_URL`, `GUIDE_SERVICE_URL`, `DB_API_BASE_URL`, `CORS_ORIGINS`, `CHAT_API_PORT`, `API_PORT_DB_API`, `MLLP_PORT`, `FRONTEND_DIST` |
| Access | `ENVIRONMENT`, `TRUST_X_FORWARDED_FOR`, `PAGE_IS_ELSEWHERE`, `EXPERIMENT_WORKFLOWS`, `EXPERIMENT_OPEN`, `MATCH_CHECK_WORKFLOWS` |
| Secrets | `HF_API_TOKEN`, `TYPESAFE_API_KEY`, `AGENTS_DATABASE_URL`, `AGENT_SERVICE_APP_KEY`, `AGENT_SERVICE_PASS_KEY`, `HUB_APP_KEY`, `GUIDE_APP_KEY`, `MONGODB_URI`, `VECTOR_DATABASE_URL`, `SERVICE_TOKEN`, `GATE_PASSWORD` |
| The agent service with Temporal ([`service_agents/`](service_agents/config.py)) | `TEMPORAL_ADDRESS`, `TEMPORAL_NAMESPACE`, `TASK_QUEUE`, `AGENTS_TOOLS_URL`, `AGENTS_CLIENT`, `AGENTS_FILE`, `AGENTS_APPROVAL_HOURS`, `AGENTS_RETRY_SECONDS`, and its secrets `AGENTS_APP_KEY` and `AGENTS_PASS_KEY`. Its limits cost money, so ask Joe first: `AGENTS_USD_PER_RUN`, `AGENTS_MODEL_CALLS_PER_RUN`, `AGENTS_RUNS_PER_DAY`, `AGENTS_RUNS_PER_MINUTE` |
| The data hub ([`service_hub/`](service_hub/settings.py), [design](docs/design-data-hub.md)) | `HUB_KAFKA`, `HUB_MLLP_PORT`, `HUB_KAFKA_KEEPS`, `HUB_AIRFLOW_URL`, `HUB_DBT_TARGET`, `HUB_MAX_RECORDS_PER_FILE`, `HUB_MAX_RECORDS_PER_WORKSPACE`, `HUB_KEEP_DAYS`, and its secrets `HUB_DATABASE_URL` and `HUB_APP_KEY`. The app's limits for it are in `config.yaml` |
| The guideline search ([`service_guidelines/`](service_guidelines/settings.py), [design](docs/design-guidelines.md)) | `GUIDE_PUBLIC_URL`, `GUIDE_LLM_MODE`, `GUIDE_SCHEMA`, and its secrets `GUIDE_DATABASE_URL`, `GUIDE_APP_KEY` and `HF_API_TOKEN`. Its limits are in `config.yaml` |
| Other | `LOG_LEVEL`, `TRACES`. `K_REVISION` is set by Cloud Run |

And outside the app's settings:

- **Frontend:** `VITE_DB_API_URL` and `VITE_CHAT_API_URL`, read when it's built.
- **Cloud Run's size** (memory, instances): [`scripts/cloudrun.sh`](scripts/cloudrun.sh). Ask Joe before raising it.
- **Where to deploy:** the repository's variables on GitHub (`GCP_...`) that [`deploy.yml`](.github/workflows/deploy.yml) reads.
- **AWS:** `DEPLOY_...` in `.env`, and Terraform's variables ([guide](infra/terraform/README.md)).

### API Documentation

Full API documentation with request/response examples:

- **[Database API (service_db_api)](docs/api-db.md)** - Port 8001
  - Health checks, patients, encounters, claims, documents, chat logs
  - Patient summary endpoint for RAG context

- **[Chat API (service_chat)](docs/api-chat.md)** - Port 8002
  - Health check and `/triage` endpoint
  - Includes curl examples and expected responses
  - `make test-triage` for quick testing

### Documentation

- **[Design: two deployments](docs/design-dual-deploy.md)** - How one codebase serves Cloud Run and AWS
- **[Signing in and access](docs/design-access.md)** - Who can see what, and how it's checked
- **[One patient record](docs/patient-record.md)** - How growth, labs and chat share one FHIR record
- **[Agent operations](docs/agent-ops.md)** - What we decided about running agents, and what's still open
- **[Limits in the chat](docs/design-rate-limits.md)** - How many questions an account may ask, and what happens beyond that
- **[Design: agents](docs/design-agents.md)** - What agents may do, how their work is checked, and what isn't built yet
- **[The help assistant](docs/help-assistant.md)** - The robot that answers from the user guide: how the guide gets there, limits, cost, privacy
- **[Design: experiments](docs/design-experiments.md)** - Tests of the chat on the live site: what a run is, how it's judged, its limits, and the API
- **[Design: the data hub](docs/design-data-hub.md)** - HL7, CSV and X12-style files through Kafka, Airflow and dbt, and fixing what was rejected
- **[Design: guideline and policy search](docs/design-guidelines.md)** - Questions over USPSTF, CDC and Medicare documents: the agent, the MCP server, limits, and the evaluation
- **[Search by meaning](docs/design-search.md)** - What it searches, how to turn it on, and what was measured
- **[Tools over MCP](docs/design-tools.md)** - What the model may look up, how one patient stays apart, limits, and what was measured
- **[Databases](docs/databases.md)** - What MongoDB and Postgres are each used for, and why
- **[Adding a feature](docs/adding-a-feature.md)** - Where a new page, API and storage go
- **[User guide pictures](docs/user-guide-media.md)** - Taking the user guide's screenshots and GIFs again
- **[Cloud Run](docs/deploy-cloudrun.md)** - Deploying, switching on the live model
- **[Runbook](docs/runbook.md)** - What to do when something is wrong on the live site, and proposed service levels
- **[AWS Deployment Guide](docs/deploy.md)** - Complete guide to deploying CarePath to AWS EKS
- **[Infrastructure Operations](docs/infra.md)** - Day-to-day operations for deployed infrastructure (logs, scaling, rollbacks)
- **[Deployment Options](docs/deploy-rollout-options.md)** - Different strategies for deploying services
- **[Model Management](docs/models.md)** - How to download, deploy, and manage LLM models
- **[Infrastructure Guide](infra/terraform/README.md)** - Terraform setup and deployment instructions

Run `make help` for every command.

### Tech Stack

- **Backend:** Python 3.11+, FastAPI, Uvicorn
- **Databases:** MongoDB (Motor) for the record and chats, Postgres (asyncpg, on Neon) for the agents, or memory
- **HTTP Client:** httpx
- **Configuration:** pydantic-settings
- **Frontend:** React, Vite, Tailwind
- **LLM:** DeepSeek V4.1 Flash (hosted by Hugging Face); optional local Qwen models
- **Search by meaning (off):** Postgres with pgvector, bge-small-en-v1.5 with ONNX Runtime
- **Guideline search:** LangGraph, Postgres with pgvector, FastAPI, MCP Python SDK, bge-small-en-v1.5 with ONNX Runtime
- **Data hub:** Apache Kafka, Apache Airflow, dbt, FHIR R4, Postgres
- **Infrastructure:** Docker, GitHub Actions, GCP Cloud Run, AWS EKS, Terraform

## Issues

[Issues](https://github.com/joeflack4/CarePath/issues). For Joe: the [board](https://jf4.dev/carepath-board), and the [private board](https://jf4.dev/carepath-private-board) with its [private repo](https://github.com/joeflack4/CarePath-private) for security, accounts and hosting.
