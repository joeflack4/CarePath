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

## Doctors and appointments

- **Doctors:** four synthetic ones in `data/synthetic/providers.jsonl`, with a specialty and a place. Each visit has a `provider_id`. A child mostly sees the
  same pediatrician, and now and then the other one. Which visits those are follows from the date, so it's the same every time the data is made.
- **Appointments** aren't stored, because a stored date would soon be in the past. [`care.py`](../features/patient_record/care.py) works them out when somebody reads
  the record: each comes round again after a fixed number of weeks. So a date stays the same until its day comes. Times are the clinic's own, without a time zone.
- **Sam O'Neil (`MRN1005`) has nothing booked,** so that this can be tried too.
- **Read only.** Nobody can book, move or cancel anything in the app. In the chat, such a request can be passed on to staff.
- **Who sees them:** they come only with a patient's own record (`/patient-record/patients/{mrn}` and `/patients/{mrn}/summary`), under the same rule. There is no list of doctors or appointments to ask for.

## The growth chart's sign-in

The growth chart is a separate app as far as the record is concerned: it only gets data through the FHIR server, with a token.

1. CarePath makes a launch code for that patient, for someone signed in who may see them.
2. The app finds the server's endpoints and goes to authorize, with PKCE (S256) and a `state`.
3. The server gives a code, which works once and lasts a minute.
4. The app swaps the code for a token, which lasts an hour and works for that one patient. Tokens stay on the server.

For a signed-in user this happens by itself when the chart loads (`GET /growth-chart/data`): they've already been let in. The app
makes the same requests, with the same checks, inside the process.

`/fhir/auth/open?patient=` does it with a page where the visitor picks what to allow. If they say no, let a short session run
out, or close the chart, it stays closed until they open it there again or sign in again.

Launch codes, consent, tokens and open charts belong to the CarePath session they started in. Signing out, or signing in as
someone else, ends them all.

Calls from the app to CarePath's own FHIR server stay in the process. The same app can open patients from the public SMART
sandbox (`launch.smarthealthit.org`), the only outside server it accepts. Only the admin can.

**What this doesn't do:** signing in needs no password ([#13](https://github.com/joeflack4/CarePath/issues/13)), so anyone can
choose to be any patient or the admin. See [design-access.md](design-access.md).

## The chat assistant

"Ask about this" opens the chat with the patient and a question filled in. The patient summary includes recent labs, growth, the doctors seen and booked appointments,
which go into the prompt as plain lines, with today's date. To keep the live model cheap, a prompt has at most 15 tests with their 3 newest
results, the latest growth, the 3 newest visits, and the 6 newest days with each doctor.

Text in a lab message can't instruct the model, because no free text from messages is passed on: only numbers, dates, known
flags, and test names and units from our own catalog. Names of patients that a lab message created are left out too.

In mock mode, questions about labs, growth, doctors or appointments get fixed wording filled in from the record, marked as a demo answer.

## On AWS

| | |
|---|---|
| Works | Patient page, timeline, labs, lab feed, FHIR server, growth chart, chat about labs and growth. Several copies can share one database: only one loads the synthetic data, and sessions are kept in MongoDB |
| Doesn't work | The consent page and the sandbox. Browsers go there without the session, because the page and the API have different addresses |
| To make it work | Serve the page and the DB API from one HTTPS address (for example a CloudFront path to the API), and set `APP_URL` to it |
| Limits | Rate limits are counted per copy. The MLLP port is only reachable inside the container, so a real lab would need a Kubernetes service and a secure tunnel |

`make load-synthetic` also clears the record, and the next start loads it again.
