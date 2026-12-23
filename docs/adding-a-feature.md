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
`service_db_api/requirements.txt`. Give the feature its own `Settings` class, like `service_db_api/config.py`:
an `AppSettings`, with what somebody may want to tune in `config.yaml`.

### Who can use a route

A feature's routes need a signed-in user without you doing anything: `include_features` sees to that. What it can't know is
which patient a route is about, so check that yourself, with the rules in `carepath_common/access.py`:

```python
@router.get("/items/{mrn}")
async def items(mrn: str, user: User = Depends(require_user)):
    check_patient(user, mrn)  # 403 for another patient. Before any lookup, so it doesn't reveal who exists
```

- **Only the admin:** `Depends(require_admin)`.
- **A list:** a patient gets their own. Take the MRN from `user.mrn`, never only from what the caller sent.
- **An id that leads to a patient** (a document, an order): look it up, then answer 404 if `user.may_see(...)` is false, as if it
  weren't there. `get_own_or_404` in `service_db_api/routers/_listing.py` does both.
- **Before sign-in:** set `checks_access_itself=True` on the `Feature`, protect each route yourself, and add the open ones to the
  list in `tests/test_access.py`. That test goes through every route and fails for one that's open and not listed.
- **For another service of ours:** give the `Feature` an `outside` router. Its routes are served at the root without a sign-in, so each must check a
  signature or key itself. Add them to the same list, and to `SIGNED` in `carepath_common/gate.py` if staging and UAT need them.

Signing in needs no password, so anyone can be the admin. Limit what a caller can write or spend.

## 2. Storage

- **Shared store:** `Depends(get_store)` from `service_db_api.db.base` gives the current `DataStore`. Any collection name
  works, in every store ([databases.md](databases.md)). List unique fields and indexes in `INDEXES` there. `update_one` and `delete_one` each
  happen in a single step, so they're safe when several copies run.
- **Patient data:** use the shared record, `PatientRecord` in `features/patient_record/record.py`. It has locks and one-time
  loading that hold between copies too. See [patient-record.md](patient-record.md).
- **Short-lived secrets,** such as sessions: `ExpiringRecords` in `service_db_api/db/expiring.py`.
- **Its own, such as SQL:** open it in the lifespan. On Cloud Run nothing on disk survives a restart, so load sample data at
  startup.

## 3. Page

Add a component in `frontend_chat/src/components/` and an entry in `frontend_chat/src/pages.jsx`, with its id in
`services/navigate.js`. That creates the tab and the address `/#<id>`. Call the API with
`request(featureUrl('/lab-feed/items'))` from `services/api.js`. It sends the session in both deployments, and returns to the
sign-in page when the session has ended. A page is about one patient: the signed-in one, or the one the admin picked.

## 4. Tests

- Python: `tests/`. The `target` fixture runs a test against both shapes; `target.db("/lab-feed/items")` calls a feature. It
  starts signed in as the admin; `target.sign_in("MRN1001")` changes to a patient. Add your routes to the tests in
  `tests/test_access.py` where a patient tries to reach someone else.
- Browser: `frontend_chat/tests/`. `signIn(page, mrn)` in `fixtures.js` does the same there.

## Things that differ between deployments

| | Cloud Run | AWS |
|---|---|---|
| Copies running | One at most, stopped when idle | Several |
| In-memory sessions | Work, lost on restart | Don't work across copies. Use `ExpiringRecords` |
| Own public address | `APP_URL` environment variable | Not set |
| Ports | One web port. Another listener can only be reached from inside the container | Needs a Kubernetes service |
| Page and API | Same address, so cookies work | Different addresses. The page sends its session as `Authorization: Bearer` |

The page may only load scripts and data from its own address (`SECURITY_HEADERS` in `service_combined/app.py`), so call
other servers from the API.

## Running several copies side by side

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
