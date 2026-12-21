# Apps

The Apps page (`/#apps`) opens two finished apps that were built separately from CarePath:

| App | Address | What it shows |
|---|---|---|
| Growth chart | `/apps/growth-chart/` | A child's height, weight and BMI on the CDC 2000 curves, read over SMART on FHIR |
| Lab feed | `/apps/lab-feed/` | HL7 v2 lab messages arriving over MLLP, stored in SQLite and served as FHIR R4 |

They're TypeScript (Express, React, D3) and stay that way. All data is synthetic.

## How it fits together

```
Browser ──▶ CarePath (Python) ──▶ /apps/<name>/... ──▶ apps/server.mjs (Node, 127.0.0.1)
              starts, watches and                        ├─ growth chart, with its own SMART and FHIR server
              stops Node                                 └─ lab feed ◀── MLLP listener (127.0.0.1)
```

- **One Node process** runs both apps, to save memory. `apps/server.mjs` puts each one at the same path visitors see, so
  nothing rewrites addresses along the way.
- **`features/apps/node.py`** starts Node, waits for it, restarts it if it exits (after 0.5 s, then longer each time up to
  30 s) and stops it. Node gets only the settings it needs, never CarePath's tokens or database password.
- **`features/apps/proxy.py`** passes requests through. The destination is fixed, only these two paths are passed on, and
  request bodies are limited to 64 KB. If Node is down, visitors see a short message and the rest of CarePath still works.
- **`frontend_chat/src/components/Apps.jsx`** is the page.

## The SMART launch

CarePath plays the health record system. Picking a patient opens the growth chart's launch address with `iss` (the FHIR
server) and `launch` (which patient). The app then does the rest: discovery, authorization code with PKCE and `state`,
token exchange. Tokens stay in Node's memory; the browser gets an HTTP-only cookie limited to `/apps/growth-chart/`.

The synthetic SMART and FHIR server is the one the growth chart came with, at `/apps/growth-chart/mock`. Its `launch` value
is the patient's id, not a random one-time value as a real record system would use.

"Open without a patient" on the page also offers the public SMART sandbox (needs internet) and test launches for access
denied, a missing scope and an expired token.

## Limits

There's no sign-in, so visitors can only do this much:

- Sessions, codes and tokens expire within an hour, and at most 1,000 of each are kept.
- "Send sample messages" takes no input. It sends eight messages made on the server, one batch at a time for everybody, with
  a 10 second pause after it.
- The newest 1,000 lab messages are kept, with the results that belong to them. One message can be 256 KB at most.
- Everything is in memory. A restart signs people out and reloads the sample feed (57 messages: 51 processed, 5 rejected,
  1 duplicate).

## Working on the apps

```bash
make install-features   # Install and build (Node 22.13+)
make test-apps          # The apps' own tests
make run-combined       # The whole of CarePath, apps included
```

Run `make install-features` again after changing anything under `apps/`. The apps also run alone; see
[growth-chart](../apps/growth-chart/README.md) and [lab-feed](../apps/lab-feed/README.md).

## Settings

| Variable | Default | Meaning |
|---|---|---|
| `APP_URL` | `http://localhost:PORT` | CarePath's public address, for the sign-in redirect. The Cloud Run deploy sets it |
| `MLLP_PORT` | `PORT` + 1 | The lab feed's listener, on `127.0.0.1` |
| `APPS_PORT` | `PORT` + 2 | Node, on `127.0.0.1` |
| `APPS_ENABLED` | `true` | `false` doesn't start Node |
| `APPS_URL` | | Where Node is, if something else runs it (AWS) |
| `CAREPATH_URL` | `/#apps` | Where "Back to CarePath" goes (AWS) |

Without `PORT`, the internal ports are any free ones. A sign-in cookie belongs to one address, so a launch from another
address, such as `127.0.0.1`, is sent to `APP_URL` first. If `APP_URL` isn't set and the service isn't on localhost,
launches are refused with a message.

## On AWS

Node runs as its own `apps` service (image, deployment and Kubernetes service), and the DB API passes `/apps/...` to it.
There's always exactly one copy, because sessions and messages are in its memory. `docker compose up --build` runs the
same shape, and CI tests a launch through it.

- The page and the API have different addresses there, so the Apps page links to the DB API's address, and "Back to
  CarePath" returns to the frontend's.
- Visitors can only reach the apps when `expose_db_api = true`. That also gives the sign-in redirect its address.
- The load balancer has no HTTPS, so neither do the apps.
- This hasn't been run on a real cluster, only with compose and `terraform validate`.

## Adding another app

1. Put it in `apps/<name>/`, as a workspace in `apps/package.json`. Its page must use relative addresses.
2. Mount it in `apps/server.mjs` at `/apps/<name>`.
3. Add the name to `APPS` in `features/apps/proxy.py` and a card to `Apps.jsx`.
