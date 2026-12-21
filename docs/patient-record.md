# One patient record

Growth measurements and lab results are stored together as FHIR R4 `Patient` and `Observation` resources in CarePath's own
data store: in memory on Cloud Run, in MongoDB on AWS. The patient page, the growth chart, the lab feed and the chat
assistant all read that one record. All data is synthetic.

```
synthetic lab ─ HL7 v2 over MLLP ─▶ lab_feed ─┐
                                              ▼
CarePath's own patients and visits ──▶ patient_record (DataStore) ──▶ patient page (timeline, labs)
                                              │        └──────────▶ chat: /patients/{mrn}/summary
                                              ▼
                              fhir_server (FHIR R4, needs a token)
                                              ▲
                        growth_chart (SMART app) ──▶ growth panel on the patient page
```

## Lab messages

- `features/lab_feed` listens on `127.0.0.1:MLLP_PORT` (2575 by default; another free port if that one is taken). Nothing
  outside the computer or container can reach it, because MLLP has no sign-in or encryption.
- At startup it sends 57 synthetic messages through its own listener: 51 are processed, 5 rejected and 1 is a duplicate.
- A message is checked completely before anything is stored, so a rejected one changes only the message log.
- Locks in the data store on the control id and the order keep duplicates and corrections right when messages arrive
  together, even at different copies of the app. A message interrupted halfway can be sent again.
- A correction replaces the result, raises its version and keeps the earlier value.
- A lab message never changes who a patient is. If its birth date doesn't match the record, it's rejected.
- The log keeps the newest 300 messages that arrive after startup (`MAX_LIVE_MESSAGES`). Older ones go, along with the results
  they added. A repeat of a dropped message is then no longer recognised.

## The growth chart's sign-in

The growth chart is a separate app as far as the record is concerned: it only gets data through the FHIR server, with a token.

1. "Open growth chart" makes a launch code for that patient and opens the app's launch address.
2. The app finds the server's endpoints and sends the visitor to authorize, with PKCE (S256) and a `state`.
3. The visitor picks what to allow. Codes work once and last a minute.
4. The app swaps the code for a token, which lasts an hour and works for that one patient. Tokens stay on the server. The
   browser gets an HTTP-only cookie.

Calls from the app to CarePath's own FHIR server stay in the process. The same app can open patients from the public SMART
sandbox (`launch.smarthealthit.org`), the only outside server it accepts.

**What this doesn't do:** CarePath has no sign-in ([#13](https://github.com/joeflack4/CarePath/issues/13)), so anyone can
approve access, and the patient page shows the same synthetic data without a token. The flow is real, but it protects demo data
from nobody in particular until people sign in.

## The chat assistant

"Ask about this" opens the chat with the patient and a question filled in. The patient summary includes recent labs and growth,
which go into the prompt as plain lines. To keep the live model cheap, a prompt has at most 15 tests with their 3 newest
results, the latest growth, and the 3 newest visits.

Text in a lab message can't instruct the model, because no free text from messages is passed on: only numbers, dates, known
flags, and test names and units from our own catalog. Names of patients that a lab message created are left out too.

In mock mode, questions about labs or growth get fixed wording filled in from the record, marked as a demo answer.

## On AWS

| | |
|---|---|
| Works | Patient page, timeline, labs, lab feed, FHIR server, chat about labs and growth. Several copies can share one database: only one loads the synthetic data, and sign-ins are kept in MongoDB |
| Doesn't work | The growth chart. Its session is a cookie, so the page and the API need one address, and there they have two. The page says so and still shows the latest measurements |
| To make it work | Serve the page and the DB API from one HTTPS address (for example a CloudFront path to the API), and set `APP_URL` to it |
| Limits | Rate limits are counted per copy. The MLLP port is only reachable inside the container, so a real lab would need a Kubernetes service and a secure tunnel |

`make load-synthetic` also clears the record, and the next start loads it again.
