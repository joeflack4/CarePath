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
- **Vector database integration** scaffold (Pinecone, not wired in MVP)
- **Demo sign-in** as a synthetic patient or the admin, with access checked on the server for every request
- **Simple distributed tracing** with trace IDs
- **PHI scrubbing** placeholder for HIPAA compliance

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
make target-off t=cloudrun    # Switch one off or on (t=aws or t=cloudrun), then merge to main
```

### Quick start

Needs Python 3.11+ and Node 22+. No database, accounts or keys:

```bash
source env/python_venv/bin/activate
make install-dev
make frontend-install
make run-combined   # http://localhost:8080. Uses mock mode unless you have a .env or set DEFAULT_LLM_MODE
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

### Project structure

```
deploy/targets.json    On/off switch and settings for each deployment
service_chat/          Chat API: /triage, LLM clients, prompt building, limits
service_db_api/        Data API: patients, encounters, claims, documents, chat logs
  db/                  Data stores: MongoDB, Postgres and memory, behind one interface
service_combined/      Everything as one service, for Cloud Run
features/              Self-contained features (see docs/adding-a-feature.md)
  patient_record/      The shared FHIR record, and the patient page's API
  lab_feed/            HL7 v2 messages over MLLP, into the record
  fhir_server/         The record as read-only FHIR R4, behind a small SMART authorization server
  growth_chart/        A SMART app that reads the record and draws CDC growth curves
  agents/              The clinic service agent, lab review, their rules, and the recorded runs
  inbox/               A patient's messages, and passing a request on to the clinic
carepath_common/       Web setup shared by the services
evals/                 Tests of real models (tool calling, the agent's recorded runs) and of the rate limits
frontend_chat/         React frontend and browser tests
data/synthetic/        Synthetic data
infra/terraform/       AWS infrastructure
Dockerfile             All images: db-api, chat-api, combined
tests/                 Python tests
```

### Configuration

Copy `.env.example` to `.env`. Every setting is defined in `service_chat/config.py` or `service_db_api/config.py`.

### API Documentation

Full API documentation with request/response examples:

- **[Database API (service_db_api)](docs/api-db.md)** - Port 8001
  - Health checks, patients, encounters, claims, documents, chat logs
  - Patient summary endpoint for RAG context

- **[Chat API (service_chat)](docs/api-chat.md)** - Port 8002
  - Health check and `/triage` endpoint
  - Includes curl examples and expected responses
  - `make test-triage` for quick testing

See `notes/mvp-ig/` for detailed implementation guides.

### Documentation

- **[Design: two deployments](docs/design-dual-deploy.md)** - How one codebase serves Cloud Run and AWS
- **[Signing in and access](docs/design-access.md)** - Who can see what, and how it's checked
- **[One patient record](docs/patient-record.md)** - How growth, labs and chat share one FHIR record
- **[Agent operations](docs/agent-ops.md)** - What we decided about running agents, and what's still open
- **[Limits in the chat](docs/design-rate-limits.md)** - How many questions an account may ask, and what happens beyond that
- **[Design: agents](docs/design-agents.md)** - What agents may do, how their work is checked, and what isn't built yet
- **[Design: experiments](docs/design-experiments.md)** - Tests of the chat on the live site: what a run is, how it's judged, its limits, and the API
- **[Databases](docs/databases.md)** - What MongoDB and Postgres are each used for, and why
- **[Adding a feature](docs/adding-a-feature.md)** - Where a new page, API and storage go
- **[User guide pictures](docs/user-guide-media.md)** - Taking the user guide's screenshots and GIFs again
- **[Cloud Run](docs/deploy-cloudrun.md)** - Deploying, switching on the live model
- **[AWS Deployment Guide](docs/deploy.md)** - Complete guide to deploying CarePath to AWS EKS
- **[Infrastructure Operations](docs/infra.md)** - Day-to-day operations for deployed infrastructure (logs, scaling, rollbacks)
- **[Deployment Options](docs/deploy-rollout-options.md)** - Different strategies for deploying services
- **[Model Management](docs/models.md)** - How to download, deploy, and manage LLM models
- **[Infrastructure Guide](infra/terraform/README.md)** - Terraform setup and deployment instructions
- **[AI Service Upgrade](notes/chat-upgrade.md)** - Step-by-step guide for deploying Qwen LLM

Run `make help` for every command.

### Tech Stack

- **Backend:** Python 3.11+, FastAPI, Uvicorn
- **Databases:** MongoDB (Motor) for the record and chats, Postgres (asyncpg, on Neon) for the agents, or memory
- **HTTP Client:** httpx
- **Configuration:** pydantic-settings
- **Frontend:** React, Vite, Tailwind
- **LLM:** DeepSeek V4.1 Flash (hosted by Hugging Face); optional local Qwen models
- **Vector DB (Future):** Pinecone
- **Infrastructure:** Docker, GitHub Actions, GCP Cloud Run, AWS EKS, Terraform
