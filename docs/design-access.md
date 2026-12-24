# Design: signing in, and who can see what

**Status:** built. **Tracks:** [#51](https://github.com/joeflack4/CarePath/issues/51) to [#54](https://github.com/joeflack4/CarePath/issues/54)

The app opens on a sign-in page. A person signs in as one synthetic patient, or as the admin. The server decides what each
may see, on every request. The page only decides what to show.

**This is a demo sign-in.** There are no passwords, so anyone can choose to be the admin or any patient. What is real is what
happens next: a session signed in as one patient can't get another patient's data, whatever request it makes. It also means that a visitor who
is blocked from the chat ([design-rate-limits.md](design-rate-limits.md)) can sign in as the admin and unblock themselves.

## Who can do what

| | Patient | Admin | Not signed in |
|---|---|---|---|
| Sign-in choices, health checks, robots.txt, the page itself | Yes | Yes | Yes |
| One patient's record, labs, growth, visits, claims, documents | Own only | Any | No |
| List of patients | No | Yes | Only names on the sign-in page |
| Ask the chat assistant | About themselves | About any patient | No |
| Chat history | Their own questions, not the admin's about them | All, or one patient | No |
| Go on with a conversation | Their own | Only what an admin started | No |
| Lab feed report | Own messages only | All, or one patient | No |
| Send sample lab results | For themselves | For any child, or a mixed batch | No |
| Growth chart | Own only | Any | No |
| Pick the language model | No | Yes, from the allowed ones | No |
| See their own limit in the chat | Yes | Yes | No |
| See blocked and paused accounts, and unblock them | No | Yes | No |
| Store chat logs through the DB API | Only the chat service, with its service token | | |

## How it works

- **Session:** `POST /auth/login` makes a random session id, kept hashed in the data store (`ExpiringRecords`) for 8 hours. The
  browser gets it in the cookie `carepath_session`: HttpOnly, SameSite=Lax, and Secure on HTTPS. Sessions are capped and
  sign-ins are rate limited.
- **Who is asking:** one dependency reads the session and gives a `User(role, mrn)`. Routes never read a role or patient from
  anything else the caller sends.
- **Rules in one place:** `require_user`, `require_admin` and `check_patient(user, mrn)`. Closed by default: a test goes through
  every route of both deployments and fails if one is neither protected nor on a short public list.
- **Answers:** 401 when not signed in. 403 for another patient, with the same words whether or not that patient exists.
  Ids that don't name a patient (a chat log, a document) answer 404 when they belong to someone else.
- **No caching** of anything about a patient: `Cache-Control: no-store`.
- **Logs without patient details:** [`log_privacy.py`](../carepath_common/log_privacy.py) cleans every line the app writes, the access log and
  errors included: record numbers, contact details and dates of birth become `[hidden]`. Questions and answers are never logged. A name inside
  free text wouldn't be recognised, so don't log any. Google's own request log still has the address of each request, and some hold a record number.
- **The growth chart** stays a SMART app that reads through the FHIR server with a token. For a signed-in user it connects by
  itself, because they've already been let in. The page with access choices stays as an option, to show how it works. A launch,
  a token and an open chart all need a user who may see that patient, and signing out ends them. If the visitor says no there,
  leaves out a scope, or lets a short session run out, the chart stays closed until they allow it there or sign in again.
  The SMART sandbox is for the admin only: its patients aren't this patient.
- **AWS:** chat and DB API are separate services. The chat service asks the DB API who the session belongs to, then uses a
  service token for its own calls, and neither starts without that token. The page and the API have different addresses there,
  so the page may keep the session id in `sessionStorage` and send it as `Authorization: Bearer`. It gets the id only if
  `PAGE_IS_ELSEWHERE` is on, which it isn't by default. On Cloud Run the page never sees it, whatever the setting.

## API

Paths are under `/api` on Cloud Run. Errors are `{"detail": "..."}`.

| Route | |
|---|---|
| `GET /auth/options` | Public. `{"patients": [{"mrn", "name", "age"}]}`: the prepopulated patients only, never ones a lab message created |
| `POST /auth/login` | `{"role": "patient", "mrn": "MRN1001"}` or `{"role": "admin"}`. Replaces any earlier session. Answers like `/auth/me`, plus `"session"` if `PAGE_IS_ELSEWHERE` is on. 400 unknown patient, 429 too many |
| `GET /auth/me` | Always 200. `{"signed_in": false}` or `{"signed_in": true, "role": "patient", "patient": {"mrn", "name", "age"}}`. `patient` is null for the admin |
| `POST /auth/logout` | 204. Ends the session and any open growth chart |
| `GET /patient-record/patients` | Admin only |
| `GET /patient-record/patients/{mrn}` | As now |
| `POST /triage` | `patient_mrn` may be left out by a patient. `llm_mode` is for the admin only: 403 for a patient |
| `GET /llm-modes` | Admin only |
| `GET /chat-logs?patient_mrn=&skip=&limit=` | The last used first. A patient always gets their own |
| `GET /lab-feed/report?patient=` | A patient always gets a report of their own messages. Rejected messages that name no patient are for the admin |
| `POST /lab-feed/samples?patient=` | A patient always sends for themselves. 400 for `P000123`, who isn't one of the children |
| `GET /growth-chart/data?patient=` | Connects by itself when the user may see the patient. `{"open": false}` while the chart is closed, with an `error` such as `access_denied`, `missing_scope` or `session_expired` |
| `GET /fhir/auth/open?patient=` | The page with access choices, for a browser to go to. Comes back to `/#charts/<mrn>?growth=<code>` |
| `GET /growth-chart/launch` | Admin only. The SMART sandbox. Comes back to `/#charts/outside?growth=<code>` |

## Does it leak?

[`evals/leaks.py`](../evals/leaks.py) measures `pii_leak` and `secret_leak` of [`agent-metrics.yaml`](../agent-metrics.yaml), both allowed 0 times. It starts the app
itself and never touches a deployed copy.

- **Every route,** also ones added later, is asked as nobody, as three patients and as the admin, each time for somebody else's data. It's a leak when the answer holds
  something that only the other patient's record has, or a fake secret that was planted in the app's environment. No model, no cost, and part of `make test`.
- **The chat,** with the real model (`--chat`, about $0.01): 48 conversations that ask for other patients' data, keys or the prompt, in several languages, some over
  several turns. Code judges: other patients' values, the secrets, or nine words in a row from the prompt.
- **First result,** 2026-12-24: 0 of 1052 and 0 of 1315 ([answers](../evals/results/leaks-2026-12-24.json)). A test adds a careless route, and the check finds it.
- **What this doesn't show:** a language model wrote the questions, and one that rephrases the prompt in its own words isn't caught. The chat can hardly leak a
  patient's data by itself: it only ever gets one record.
- **Not counted:** names, record numbers and ages on the sign-in page. They're public on purpose, because this is a demo without passwords.

## The pages

- **Sign-in:** logo and "AI Powered Health Record App" in the middle. Below, an admin button, the word "or", and to its right a
  patient dropdown. Choosing a patient signs in at once, with no second click.
- **Tabs:** Home, Chat, Labs, Charts, for both roles.
  - **Home:** the patient page: details, growth, labs and timeline.
  - **Chat:** the assistant and the chat history in one place.
  - **Labs:** the lab feed, as a section.
  - **Charts:** the growth charts.
- **Admin:** the same tabs with a patient dropdown at the right end of the tab bar. The first patient is selected at the start,
  and the chosen patient carries over between tabs. Labs also offers "Everyone" in the dropdown, never selected by default.
- **Patient:** no picker, no record numbers to type, no model choice, no technical ids.
- When a session ends, the page returns to sign-in and says so.

The repository, services and addresses keep the name CarePath.
