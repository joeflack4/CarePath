# Design: the data hub

**Tracks:** the "health data pipeline" demo. **Status:** built, live on Cloud Run, and tested on EKS, which is off again ([evidence](evidence/data-hub-deployed-2026-12-27.md), [video](https://www.youtube.com/watch?v=e--fvrvwLzg)). `ingestion.enabled` in `deploy/targets.json` is its switch.

The data hub takes in health data from outside: HL7 v2 lab messages, CSV eligibility files, and X12-style claims (a part of the 837P format, not all of it).
Every record goes through Kafka. Airflow runs the steps that check it, map it to FHIR and load it into PostgreSQL, and dbt tests what was loaded. A person fixes
and replays what was rejected, on a page of CarePath. All data is synthetic.

It's a service of its own, `service_hub/`, beside today's [lab feed](patient-record.md), which stays as it is. The hub uses the lab feed's HL7 reader and its rules.

## The way of a record

```mermaid
flowchart LR
    page["Data hub page<br/>React"] --> app["CarePath<br/>FastAPI"] --> hub["Hub API<br/>FastAPI"]
    lab["Lab system"] -- MLLP --> hub
    hub -- "1. keeps the record" --> pg[("PostgreSQL")]
    hub -- "2. publishes it" --> k{{"Kafka<br/>intake.hl7<br/>intake.eligibility<br/>intake.claims"}}
    k -- "starts a run" --> d1
    subgraph airflow["Airflow"]
        d1["consume"] --> d2["validate"] --> d3["map_to_fhir"] --> d4["load"]
        d4 -- "something was loaded" --> c1["dbt build"] --> c2["quarantine"] --> c3["dbt test"]
    end
    d4 -- "FHIR resources" --> pg
    d2 -. rejected .-> person(["A person fixes it"])
    c2 -. rejected .-> person
    person -- replay --> hub
```

In more detail:

```
 page (React) ─▶ app: features/data_hub ─▶ hub API ──▶ Kafka: intake.hl7, intake.eligibility, intake.claims
 lab system ──────── MLLP ───────────────▶ (FastAPI)        │
                                             │              ▼   Airflow: one DAG for each topic
                                             │        consume ▶ validate ▶ map_to_fhir ▶ load ──┐
                                             │                     │ rejected                   ▼
                                             ▼                     ▼              Airflow: data_checks
                                        PostgreSQL ◀── hub.records, hub.fhir_resources ◀── dbt build ▶ quarantine ▶ dbt test
```

1. **Intake.** The hub API cuts a file into records: an HL7 message, a CSV row (with the header line), or one claim transaction (with its envelope). It writes each to
   `hub.records` first, then publishes it. A record that couldn't be published is published later, so nothing accepted is lost.
2. **One DAG for each topic:** `hl7_results`, `eligibility`, `claims`. New messages start it. Its tasks are `consume`, `validate`, `map_to_fhir` and `load`.
3. **`data_checks`** runs after any of them has loaded something. dbt builds typed views and tables from the FHIR resources and tests them. A record that fails a
   test which spans records, such as "every claim has a known patient", is taken out again and rejected with that reason (`quarantine`). Then the tests must pass.
4. **Rejected records** wait on the page. A person edits the text and replays it: a new attempt, through the same topic and the same steps. The old text, the new
   text, who and when are all kept.

## Decisions

- **Postgres holds the state, Kafka moves the work.** Offsets are committed after the database transaction, so a crash means that a message is read again, not lost.
  Each step changes a record only from the status before it, so doing it twice changes nothing.
- **The steps are commands** (`python -m service_hub.steps load --kind claim --run RUN`), in a Python environment of their own in Airflow's image. So Airflow's packages and ours don't
  have to agree, each step can be run and tested without Airflow, and the DAG files stay short.
- **Rules about one record are in Python, rules between records are in dbt.** The first can say what's wrong before anything is stored. The second need the other data.
- **A workspace for each visitor.** Anyone may try the site, so each visitor sees only what they sent. Every key starts with the workspace. Old workspaces are deleted.
- **Text, not files.** The browser reads the file and sends its text as JSON, with a size limit. Nothing is ever written to disk or unpacked.

## Duplicates and changes

| Kind | Its key | The same content again | The same key, other content |
|---|---|---|---|
| HL7 | Message control id (MSH-10) | `duplicate` | `duplicate`, as in the lab feed. A result changes only by a message with status C for the same order |
| Eligibility | Payer, member id and start of coverage | `duplicate` | An update: the newer one counts |
| Claim | Payer and claim number (CLM01) | `duplicate` | Rejected, unless CLM05-3 is 7 (replaces it) or 8 (voids it) |

A 7 or an 8 for a claim that isn't loaded is rejected. A record whose key a newer one took (an update or a replacement) stays `loaded`, with `record_key`
null and `replaced_by`. If the newer one is rejected, it gets its key back, and its resources. A resource is what the loaded records that gave it say, in
the order they were loaded, so it can be made again without any one of them.

## Statuses

`received` (stored) ▶ `queued` (in Kafka) ▶ `consumed` ▶ `valid` ▶ `mapped` ▶ `loaded`. Or it ends as `rejected`, `duplicate`, `replayed` (a newer attempt took its place), or `dismissed`
(a person decided not to fix it). `rejected_by` says who rejected it: `validate`, `load` or `dbt`.

## Contract between the parts

**Tables:** [`service_hub/schema.sql`](../service_hub/schema.sql). dbt reads `hub.*` and writes only to the schemas `hub_dbt` (models) and `hub_dbt_failures` (rows that failed a test).

**Kafka message.** Key: `<workspace>:<record key's patient, or record id>`. Value, JSON: `{"record_id", "workspace", "kind", "file_id", "line", "attempt", "replay_of", "received_at", "raw"}`.
Kind is `hl7`, `eligibility` or `claim`. Topics: `intake.hl7`, `intake.eligibility`, `intake.claims`. Three partitions each.

**Steps.** `python -m service_hub.steps <step> --run <run id> [--kind <kind>]`. The last line on stdout is JSON with counts. Exit 0 if the step worked, even if records were rejected.

| Step | Does |
|---|---|
| `consume --kind K` | Reads what's in the topic (at most 500, or until 3 s without a new one), stores it as `consumed` with this run, then commits the offsets |
| `validate --kind K` | `consumed` to `valid` with `parsed`, or `rejected` with `reasons` |
| `map --kind K` | `valid` to `mapped`, with `resources` (FHIR R4 JSON) |
| `load --kind K` | `mapped` to `loaded`, `duplicate` or `rejected`. Writes `hub.fhir_resources`, one transaction for each record |
| `quarantine` | Reads dbt's `run_results.json` and failure tables. Rejects the records in them, and takes out their resources. Saves `hub.checks` |
| `finish [--kind K] [--failed]` | Closes the row in `hub.runs`. After a `dbt test`, it also keeps that round's `hub.checks` |

`validate`, `map` and `load` take every record of the kind that waits for them, also what an earlier run left. `--dag NAME` names the DAG in `hub.runs`,
which otherwise follows from the kind (`data_checks` without one). A `quarantine` that comes after `dbt test` saves round 2.

**HTTP API of the hub.** `Authorization: Bearer <HUB_APP_KEY>`, `X-Workspace` (32 to 64 letters or digits), `X-User` (shown in the history). Errors are `{"detail": "words fit to show"}`.

| Call | Answer |
|---|---|
| `GET /api/health`, `GET /api/ready` | The first needs no key. The second: `{"database", "kafka", "airflow"}`, each true or false |
| `POST /v1/files` `{"name", "text", "kind"?}` | 202 `{"file_id", "kind", "records": [id]}`. Without `kind`, it's told from the text. 413 over the size limit, 422 if it's none of the three |
| `POST /v1/samples` `{"kind", "what": "good" \| "mistakes" \| "repeat"}` | The same. `repeat` sends the last good sample again |
| `GET /v1/samples/{kind}/{what}` | `{"name", "text"}`: a sample file, to download |
| `GET /v1/overview` | `{"ready": {...}, "counts": {kind: {status: n}}, "topics": [{"name", "kind", "messages", "waiting"}], "runs": [Run], "checks": {"at", "passed", "failed", "warned", "tests": [Check]}}` |
| `GET /v1/records?kind=&status=&limit=&before=` | `{"records": [Record without raw, parsed, resources], "more": bool}`, newest first. `before` is an id |
| `GET /v1/records/{id}` | `Record`, with `raw`, `parsed`, `resources`, `events: [{"at", "what", "who", "detail"}]`, and `attempts: [{"id", "attempt", "status", "received_at"}]` |
| `POST /v1/records/{id}/replay` `{"raw"}` | 202 `{"id": new id}`. 409 if it isn't `rejected` any more |
| `POST /v1/records/{id}/dismiss` `{"note"?}` | 200. 409 as above |
| `GET /v1/topics/{name}/messages?limit=` | `{"messages": [{"partition", "offset", "at", "key", "record_id", "raw"}]}`: the newest of this workspace, read from Kafka itself |

A file has at most `HUB_MAX_RECORDS_PER_FILE` records of 50,000 characters (413), and an HL7 value has at most 1,000. A workspace that is full of records still
waiting answers 429. `limit` of `/v1/records` is 1 to 200. A topic's `messages` and `waiting` count the whole topic, and runs and checks are of all workspaces.
CSV `status` is `active` or `cancelled`.

- `Record`: `{"id", "kind", "status", "summary", "file_name", "line", "reasons": [{"where", "text"}], "warnings": [{"where", "text"}], "rejected_by", "attempt", "replay_of", "replaced_by", "run_id",
  "topic", "partition", "offset", "received_at", "updated_at"}`
- `Run`: `{"id", "dag", "kind", "status": "running" | "success" | "failed", "started_at", "finished_at", "counts": {...}, "step"}`
- `Check`: `{"name", "words", "status": "pass" | "warn" | "fail", "failures", "found"}`. `found` is how many rows failed it before the quarantine. `words` is a sentence for people, such as "Every claim has a known patient".

**The app** serves the same calls to a signed-in admin at `/data-hub/...` (`/api/data-hub/...` on Cloud Run), without `/v1`, and `GET /data-hub/status`: `{"available": bool}`. It adds the key, the
workspace (the visitor's hash) and its own limits. Without `HUB_URL`, `available` is false and the page's tab isn't there.

**Settings of the hub:** `HUB_DATABASE_URL`, `HUB_APP_KEY` (32 characters or more), `HUB_KAFKA` (bootstrap servers), `HUB_MLLP_PORT` (0: off), `HUB_KAFKA_KEEPS` (false: Kafka starts empty, so what was queued is
queued again at a start, with what was consumed, valid or mapped; false is the default), `HUB_DBT_TARGET` (dbt's `target` folder, for `quarantine`), `HUB_AIRFLOW_URL`, `HUB_MAX_FILE_BYTES` (200000), `HUB_MAX_RECORDS_PER_FILE` (200), `HUB_MAX_RECORDS_PER_WORKSPACE` (1000), `HUB_KEEP_DAYS` (7).
A secret may come from a file in `SECRETS_DIR`, as for the other services.
Only the API needs `HUB_APP_KEY`. A database with its own certificate authority (RDS) names it with `sslrootcert` in the URL. The API runs as
`uvicorn service_hub.main:app`. MLLP listens on 127.0.0.1 only, as the lab feed's does. **Settings of the app:** `HUB_URL`, `HUB_APP_KEY`, and the limits in `config.yaml`.

## Airflow and dbt

- **What starts a topic's DAG:** an asset watched by the Kafka provider's `KafkaSharedStreamTrigger` (a consumer group `airflow-watch-<kind>`), which commits an
  offset only after Airflow has stored the event. `common.messaging`'s `MessageQueueTrigger` was tried first: it ends after each message and is started again,
  here about once in ten seconds, so a large file kept its DAG starting empty runs for a long time. Airflow 3.4 makes one run for each event unless a DAG
  asks for batching, which these do. Every 10 minutes each DAG also runs anyway, and takes up what a failed run left.
- **A run with nothing to take** skips the rest after `consume`. `finish` closes the run in `hub.runs`; a task `failed` does it, with `--failed`, when a step didn't work.
- **`data_checks`:** `dbt build`, where failed tests are findings and skip the tables after them; `quarantine`; then `dbt run` and `dbt test`, which must pass
  (only `dbt test`'s results are kept as round 2). If something bad was loaded between the two, it quarantines once more.
- **dbt** runs through `service_hub/dbt/run.py`, which makes its connection from `HUB_DATABASE_URL`. Both images of Airflow's parts and the steps use one `HUB_DBT_TARGET`.
- **Airflow's settings:** its own `AIRFLOW__...` variables, or `HUB_AIRFLOW_DATABASE_URL`, `HUB_AIRFLOW_JWT_SECRET`, `HUB_AIRFLOW_FERNET_KEY` and `HUB_AIRFLOW_PASSWORD`
  (the page's user is `admin`; no password is needed only with `SIMPLE_AUTH_MANAGER_ALL_ADMINS`). The one-container `all` makes up a JWT secret if none is given.
- **On one computer:** `docker-compose.hub.yml`, or `docker-compose.hub-single.yml` for the one-instance shape; `scripts/hub_check.py` checks either from end to end.
  MLLP is passed on to the computer's own port 2576 by a small container, since the hub listens for it on its loopback only.

## Where it runs

A third key in `deploy/targets.json`, `runs_on.ingestion`: `cloudrun` or `eks`. And `ingestion.enabled`, which is true for staging and the live site.

| | Cloud Run | AWS EKS |
|---|---|---|
| Kafka, Airflow | The real ones, in containers beside the hub's in **one** instance, which starts with a visit and stops when idle | A pod for Kafka with a disk, and one for each part of Airflow |
| PostgreSQL | Neon for the hub's data. Airflow's own tables are in a small Postgres in the instance | RDS |
| After a pause | Kafka and Airflow start empty, in 35 to 60 seconds. What was accepted is in Neon, and is queued again | Always on |
| Who may call it | Only CarePath's own Google identity, and the key | Only the app's pod, and the key |

## Against misuse

- **Size:** a file is at most 200 kB and 200 records, its header or envelope 2,000 characters, and all of its records together three times the file's limit. All checked while it's being cut.
- **Money:** on Cloud Run the app counts how long the hub's instance is up, its idle time included. After 60 minutes in a day, or 30 for one visitor, it stops calling it until the next day.
- **Fair use:** limits for files and reads for each address, and one stored file at a time for each workspace (429 when it's busy). Kafka drops its oldest messages before its disk is full.

## Limits

- X12-style: one claim with its lines for each transaction, professional claims only. No 835, 270 or 999 files, and no real payer rules.
- One Kafka broker, one copy of each part. It shows the way, not the scale.

## The FHIR resources

R4. Patients are referred to as `Patient/<mrn>`. dbt's staging models read exactly these places.

| From | Resource, id | What dbt reads |
|---|---|---|
| HL7 `ORU^R01` | `Patient`, the MRN, if it isn't known yet | `birthDate`, `gender`, `name[0]` |
| | `Observation`, as the lab feed makes it (`lab-<hash of order and code>`) | `code.coding[0].code`, `valueQuantity`, `status`, `effectiveDateTime`, `subject.reference` |
| CSV row | `Patient`, new or brought up to date | |
| | `Coverage`, `cov-<hash of the key>` | `status`, `subscriberId`, `beneficiary.reference`, `payor[0].identifier.value` (payer id), `payor[0].display`, `period.start`, `period.end` |
| Claim | `Claim`, `clm-<hash of the key>` | `status` (`active`, or `cancelled` for a void), `identifier[0].value` (CLM01), `patient.reference`, `insurer.identifier.value`, `provider.identifier.value` (NPI), `billablePeriod.start` and `.end`, `diagnosis[].diagnosisCodeableConcept.coding[0].code`, `item[]` (`sequence`, `productOrService.coding[0].code`, `servicedDate`, `quantity.value`, `net.value`), `total.value` |

A new workspace gets CarePath's five synthetic children as `Patient` resources, with no record behind them.

**CSV columns:** `member_id, mrn, first_name, last_name, birth_date, sex, payer_id, payer_name, plan_name, group_number, coverage_start, coverage_end, status`. `coverage_end` and `group_number` may be empty.

**Claim segments:** `ISA GS ST*837 BHT`, `NM1*85` (billing provider, NPI), `NM1*IL` (subscriber, member id) with `DMG`, `NM1*PR` (payer, id), `CLM`, `REF*EA` (the MRN), `HI` (ICD-10 codes, `ABK` and `ABF`),
then `LX SV1 DTP*472` for each line, `SE GE IEA`. The payer's id is the same as in the eligibility file.

**dbt's tests.** Those that reject: every claim has a known patient; a claim's total is the sum of its lines; no result, claim or coverage starts in the future; keys are there and unique. Those that only
warn: the patient has active coverage from that payer on the day of service.
