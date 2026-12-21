# Growth chart and lab feed

Two features that are independent of each other and of the chat. Both use synthetic data only, and need no accounts, keys,
database or extra packages. They follow [adding-a-feature.md](adding-a-feature.md).

Routes below start with `/api` on Cloud Run and with `make run-combined`, and with nothing on the AWS DB API.

## Growth chart

`features/growth_chart/`, page `/#growth-chart`. Reads a child's height, weight and BMI from a health record system and plots
them on the CDC 2000 percentile curves, ages 2 to 20.

1. `GET /growth-chart/launch?iss=<FHIR server>&launch=<id>` starts a [SMART App Launch](https://hl7.org/fhir/smart-app-launch/)
   with PKCE. `iss=mock` is the built-in server; the only other one allowed is the public sandbox at
   `launch.smarthealthit.org`.
2. The health record system sends the browser back to `/growth-chart/callback`, which checks `state` and exchanges the code.
3. The page asks for `/growth-chart/session` and `/growth-chart/chart`. The access token stays in the API's memory; the browser
   gets an HTTP-only cookie with a random id.

| File | Has |
|---|---|
| `routes.py` | Launch, callback, session, chart and sign-out |
| `smart.py` | Discovery, PKCE, token exchange and paged FHIR reads |
| `mock_ehr.py` | The built-in SMART and FHIR server. Launch ids: `demo-girl`, `demo-boy`, `denied`, `noscope`, `expired` |
| `observations.py` | Units, skipped records and the parent summary's fixed wording |
| `cdc.py`, `cdc/` | Percentile maths and the CDC's own files |

Sessions and tokens last an hour, sign-in codes five minutes, and 1000 of each are kept at most.

`APP_URL` is the service's public address, used in the sign-in redirect. The Cloud Run deploy sets it. When it's empty, the
address of the request is used.

## Lab feed

`features/lab_feed/`, page `/#lab-feed`. Receives HL7 v2 `ORU^R01` messages over MLLP, stores them in SQLite in memory, and
serves the results as FHIR R4.

| Route | Gives |
|---|---|
| `GET /lab-feed/report` | Totals, delays, rejection reasons, messages per hour and recent messages |
| `GET /lab-feed/patients`, `GET /lab-feed/tests` | What the page's menus offer |
| `GET /lab-feed/fhir/Patient/<id>` | One patient |
| `GET /lab-feed/fhir/Observation?patient=<id>&code=<LOINC>` | Results, newest first |
| `POST /lab-feed/samples` | Sends five made-up messages through the listener. Ignores anything in the request |

| File | Has |
|---|---|
| `mllp.py` | The listener, and the sender used at startup and by the sample button |
| `hl7.py` | Reads messages |
| `ingest.py` | Checks and stores a message in one transaction, and writes the answer: `AA`, `AE` or `AR` |
| `store.py` | Tables and queries |
| `catalog.py` | The lab tests that are accepted |
| `synthetic.py` | The startup feed and the sample messages |

The listener is on `127.0.0.1:2575`; change the port with `MLLP_PORT`. It can't be reached from other machines. A message may be
100 KB at most. At startup 57 messages go through it: 51 are processed, 5 rejected and 1 is a duplicate. The latest 500
messages are kept, and visitors can send 10 sample batches a minute between them.

## On AWS

| | Works? |
|---|---|
| Lab feed | Yes, but each copy of the DB API has its own feed. Sample messages reach one copy, so with several copies the counts change depending on which one answers |
| Growth chart | The API works with one copy. **The page can't sign in**, and says so: the cookie needs the page and the API to share an address. It would also need sessions that all copies share |
