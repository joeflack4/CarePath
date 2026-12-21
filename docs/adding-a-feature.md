# Adding a feature

A feature is a page, an API and maybe its own storage. It's written once and served in both deployments:
`service_combined` hosts it on Cloud Run, and `service_db_api` on AWS.

## 1. API

Create `features/<name>/__init__.py`, with the feature's other modules beside it:

```python
from contextlib import asynccontextmanager

from fastapi import APIRouter, Request

from features.base import Feature

router = APIRouter()


@router.get("/items")
async def items(request: Request):
    return await request.app.state.lab_feed.list_items()


@asynccontextmanager
async def lifespan(app):
    app.state.lab_feed = await open_storage()  # Also the place to start a listener or background task
    yield
    await app.state.lab_feed.close()


feature = Feature("lab-feed", router, lifespan)
```

Then list it in `features/__init__.py`:

```python
from features import lab_feed

FEATURES: tuple[Feature, ...] = (lab_feed.feature,)
```

Routes are at `/api/lab-feed/items` on Cloud Run and `/lab-feed/items` on the AWS DB API. Python packages go in
`service_db_api/requirements.txt`. Give the feature its own `Settings` class, like `service_db_api/config.py`.

These routes are public on Cloud Run and there is no sign-in, so limit what anonymous callers can write or spend.

## 2. Storage

- **Shared store:** `Depends(get_store)` from `service_db_api.db.base` gives the current `DataStore`. Any collection name
  works, in MongoDB and in memory. List unique fields and indexes in `INDEXES` there. `update_one` and `delete_one` each
  happen in a single step, so they're safe when several copies run.
- **Patient data:** use the shared record, `PatientRecord` in `features/patient_record/record.py`. It has locks and one-time
  loading that hold between copies too. See [patient-record.md](patient-record.md).
- **Short-lived secrets,** such as sessions: `ExpiringRecords` in `service_db_api/db/expiring.py`.
- **Its own, such as SQL:** open it in the lifespan. On Cloud Run nothing on disk survives a restart, so load sample data at
  startup.

## 3. Page

Add a component in `frontend_chat/src/components/` and an entry in `frontend_chat/src/pages.jsx`. That creates the tab and the
address `/#<id>`. Call the API with `fetch(featureUrl('/lab-feed/items'))` from `services/api.js`, which works in both
deployments.

## 4. Tests

- Python: `tests/`. The `target` fixture runs a test against both shapes; `target.db("/lab-feed/items")` calls a feature.
- Browser: `frontend_chat/tests/`.

## Things that differ between deployments

| | Cloud Run | AWS |
|---|---|---|
| Copies running | One at most, stopped when idle | Several |
| In-memory sessions | Work, lost on restart | Don't work across copies. Use `ExpiringRecords` |
| Own public address | `APP_URL` environment variable | Not set |
| Ports | One web port. Another listener can only be reached from inside the container | Needs a Kubernetes service |
| Page and API | Same address, so cookies work | Different addresses |

The page may only load scripts and data from its own address (`SECURITY_HEADERS` in `service_combined/app.py`), so call
other servers from the API.

## Running several copies side by side

To compare the three versions of the growth chart and lab feed
([#33](https://github.com/joeflack4/CarePath/issues/33)), with no Docker, accounts or keys:

```bash
make compare-demos         # Gets each pull request, installs it and opens a page linking to all three
make compare-demos-stop
make compare-demos-clean   # Also deletes the copies, in .compare-demos/
```

Run it again to pick up new commits. The versions are listed in `tools/compare_demos/versions.json`.


Each checkout can use its own ports:

```bash
make run-combined PORT=8090 MLLP_PORT=8091
make test-e2e PORT=8090

make run-db-api DB_PORT=8011                     # Separate services
make run-chat DB_PORT=8011 CHAT_PORT=8012
make frontend-dev DB_PORT=8011 CHAT_PORT=8012 FRONTEND_PORT=5183

DB_PORT=8011 CHAT_PORT=8012 docker compose up --build
```

With one local MongoDB, also give each copy its own `MONGODB_DB_NAME`.
