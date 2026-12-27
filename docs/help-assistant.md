# The help assistant

A small robot at the bottom right answers questions about using the app, from the [user guide](user-guide/README.md), with links to
the pages it used. There is also a Help page with the guide itself, and for the admin a Help desk: draft replies to customers, see
whether the drafts help, and see which questions no page answers. **The app sends nothing to anyone.** What users see is in
[the guide's Help page](user-guide/help.md).

The work is done by CarePath's own copy of MultiPaaS, the same separate service that runs the clinic service agent
([design-agents.md](design-agents.md)). Its code isn't part of this repository. CarePath only makes HTTP calls to it.

```
browser: the robot, the Help page and the Help desk (the service's JavaScript, passed on by the app)
   │  /api/help/...     the app's own address and session cookie
   ▼
CarePath (features/help): checks who is asking
   │  /v1/help/...      app key. Also sends docs/user-guide after a start
   ▼
CarePath's agent service (MultiPaaS)
   ├── the guide: schema "help" in CarePath's own Postgres
   ├── questions and drafts: the service's own database
   └── embeddings and answers: models at Hugging Face
```

## What CarePath does

- **Passes requests on** ([`features/help`](../features/help/__init__.py)), only those listed there, with typed bodies. The app key stays
  on the server. The company is always `carepath`.
- **Says who is asking:** a hash of the account and a random id of the browser, never what the browser sent. Many visitors share the
  made-up accounts, so the account alone wouldn't do.
- **Keeps to the admin** drafting replies, saying what became of a draft, the report, and closing questions. Decisions are recorded as `admin`.
- **Serves the scripts** (`/api/help/static/...`) from its own address, so the page's Content-Security-Policy stays as it was. They're kept in memory
  for 10 minutes. Like every other route here, they need a sign-in.
- **Sends the guide** ([below](#how-the-guide-gets-there)).

## The tables

The service makes and changes these, in the schema `help` of CarePath's Postgres. Its user there can use that schema and nothing
else of the app's.

| Table | Holds |
|---|---|
| `help.articles` | One page: its name, title, address, Markdown, parent page, place in the order, and a hash |
| `help.sections` | One heading and what is under it: anchor, heading, level, parent, place, the headings above it, Markdown |
| `help.links` | Each link: from which section, to which page and section, or outside, with its words and target |
| `help.passages` | A section in pieces of up to about 900 characters, with what full-text search and the search by meaning need |
| `help.syncs` | Each revision that was sent, when, and what it changed |

Sections keep their Markdown, so what the robot quotes is shown formatted. The guide is public, and the tables can be filled again from
it at any time, so they aren't [backed up](databases.md#backups) or copied to UAT.

## How the guide gets there

The site never asks GitHub for the guide: its pages are copied into the image, with their pictures (about 6 MB).

1. At a start, in the background, the app makes the pages and a revision, a hash of them ([`pages.py`](../features/help/pages.py)).
2. It asks the service which revision it has, and sends the whole guide only if that's another one. The service changes it in one
   transaction and makes vectors only for the text that changed.
3. If that fails, it's tried again with a later request, at most every 30 seconds. It's also sent again if the service turns out to
   hold another revision.

So a change of the guide reaches the site with a deploy, which a change under `docs/user-guide/` or `docs/media/user-guide/` starts.

What is changed on the way:

| In the guide | As sent |
|---|---|
| A page `chat.md`, and `README.md` | `chat`, and `guide`, the parent of the others. The order is README.md's list of pages |
| The line "User guide · Previous: ..." at the top | Left out |
| Links to other pages of the guide | Kept. A heading's address in the app is `/#help/<page>/<heading>` |
| Pictures | Served by the app, at `/api/help/media/<name>` |
| Videos (GIFs) | A link to GitHub. They're too big to copy into the image |
| Links to other documents | A link to GitHub |
| `<img>` and `<details>` | Markdown, or left out |

## Limits and cost

In [`config.yaml`](../config.yaml), under `help`. **Money: ask Joe before raising them.**

| Setting | |
|---|---|
| `HELP_MAX_PER_MINUTE` | Questions and drafts for each client address. 10 |
| `HELP_SEARCHES_PER_MINUTE` | Searches of the guide for each client address. 30 |
| `HELP_MAX_PER_DAY` | Questions and drafts, all visitors together. 300. The count restarts with the service |

The service has limits of its own: 30 questions an hour for each user, and its money limits for a run and a day, which the help
assistant shares with the clinic service agent (`AGENTS_USD_PER_DAY` in `deploy/targets.json`, $0.50 for the live site). A question is
one or a few calls of a small model, well under a tenth of a cent. It's the same prepaid Hugging Face credit as the chat's. When a
limit is reached or no model answers, the pages that fit best are still shown.

The database holds well under 1 MB of guide. Each visit asks the service what the robot shows, at most every 10 minutes, which may
wake the service.

## Where it's on

The robot, the Help page and the Settings button appear only if the app has the service's address and keys
(`AGENT_SERVICE_URL`, `AGENT_SERVICE_APP_KEY`, `AGENT_SERVICE_PASS_KEY`) and the service has its help part.

| | |
|---|---|
| Live site and UAT | On, once the service's image has the help part and the secrets below exist |
| Staging | Off. Its agent service has no database, so [`cloudrun.sh`](../scripts/cloudrun.sh) sets `AGENTS_HELP_FILE` to nothing |
| Your own computer | Off, unless you set the three settings |
| AWS | Off. The page and the API have different addresses there, and the service's scripts can't send the session |

The agent service needs:

- [`agents/help.json`](../agents/help.json): what the app is, what the robot answers, and made-up customer messages for the desk.
  [`agents/Dockerfile`](../agents/Dockerfile) copies it in and sets `AGENTS_HELP_FILE`. The image it starts from has to be a version
  of MultiPaaS with the help part ([newer version](deploy-cloudrun.md#the-agents)).
- The secrets `carepath-help-database-url` and `carepath-uat-help-database-url`, as `AGENTS_HELP_DATABASE_URL`.
  `python scripts/setup_agent_service.py uat`, then `cloudrun`, makes each one, if missing: a user `carepath_help` in the app's
  database, the schema `help`, the pgvector extension, the secret and who may read it. **A deploy fails while a secret that
  `deploy/targets.json` names doesn't exist, so run it before merging.**

**To switch it off:** take `AGENTS_HELP_DATABASE_URL` out of `deploy/targets.json` and set `AGENTS_HELP_FILE` to `""` under the
agents' `env` there, then merge. A user can hide just the robot under Settings.

## Privacy

- **What visitors type is kept** by the service, with the answers, and anyone can sign in as the admin and read it at the Help desk. The
  guide says not to type real health information, as for the chat.
- **Sent to the models:** the question, the recent messages of that chat and passages of the guide. Nothing from a patient's record:
  the help assistant can't read one. Questions about somebody's own results belong in the chat, and the robot says so.
- **Not in the app's logs:** questions and answers. A search's words are in its address, and are hidden in the app's access log.
  Google's own request log still has them.
- **In the browser:** the robot keeps its chat for the tab. It's thrown away at sign-out, when a session ends and when another account signs in. The setting to
  hide the robot is in the browser's storage, for each account.
- **Who asked** is a hash, so the service learns neither the record number nor the browser's id.

## Tests

[`tests/test_help.py`](../tests/test_help.py) runs against a small fake service in both deployment shapes.
[`help.spec.js`](../frontend_chat/tests/help.spec.js) runs the page with a made-up API and tiny stand-ins for the service's scripts.
