-- The data hub's tables (docs/design-data-hub.md). Safe to run again: the hub does at each start.
CREATE SCHEMA IF NOT EXISTS hub;

CREATE TABLE IF NOT EXISTS hub.files (
    id          uuid PRIMARY KEY,
    workspace   text NOT NULL,
    kind        text NOT NULL CHECK (kind IN ('hl7', 'eligibility', 'claim')),
    name        text NOT NULL,
    origin      text NOT NULL CHECK (origin IN ('upload', 'sample', 'mllp', 'replay')),
    size        integer NOT NULL,
    sha256      text NOT NULL,
    received_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS files_workspace ON hub.files (workspace, received_at);

CREATE TABLE IF NOT EXISTS hub.records (
    id           uuid PRIMARY KEY,
    workspace    text NOT NULL,
    kind         text NOT NULL CHECK (kind IN ('hl7', 'eligibility', 'claim')),
    file_id      uuid REFERENCES hub.files (id) ON DELETE CASCADE,
    line         integer NOT NULL DEFAULT 1,       -- Its place in the file, from 1
    raw          text NOT NULL,
    status       text NOT NULL CHECK (status IN ('received', 'queued', 'consumed', 'valid', 'mapped', 'loaded',
                                                 'rejected', 'duplicate', 'replayed', 'dismissed')),
    summary      text NOT NULL DEFAULT '',         -- One line for the list, such as "Claim CLM-1, 180.00"
    reasons      jsonb NOT NULL DEFAULT '[]',      -- [{"where", "text"}]
    warnings     jsonb NOT NULL DEFAULT '[]',
    rejected_by  text CHECK (rejected_by IN ('validate', 'load', 'dbt')),
    record_key   text,                             -- What makes it the same record, once it's valid
    content_hash text,
    parsed       jsonb,
    resources    jsonb,                            -- The FHIR resources it was mapped to
    attempt      integer NOT NULL DEFAULT 1,
    replay_of    uuid REFERENCES hub.records (id) ON DELETE SET NULL,
    replaced_by  uuid REFERENCES hub.records (id) ON DELETE SET NULL,
    run_id       text,
    topic        text,
    partition    integer,
    "offset"     bigint,
    received_at  timestamptz NOT NULL DEFAULT now(),
    updated_at   timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS records_list ON hub.records (workspace, received_at DESC);
CREATE INDEX IF NOT EXISTS records_work ON hub.records (status, kind);
-- One loaded record for each key, except updates, which take the key over in the same transaction
CREATE UNIQUE INDEX IF NOT EXISTS records_key ON hub.records (workspace, kind, record_key) WHERE status = 'loaded';

CREATE TABLE IF NOT EXISTS hub.fhir_resources (
    workspace     text NOT NULL,
    resource_type text NOT NULL,
    id            text NOT NULL,
    patient_mrn   text NOT NULL,
    resource      jsonb NOT NULL,
    record_id     uuid REFERENCES hub.records (id) ON DELETE CASCADE,  -- Null: one of CarePath's own synthetic patients
    version       integer NOT NULL DEFAULT 1,
    updated_at    timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (workspace, resource_type, id)
);
CREATE INDEX IF NOT EXISTS fhir_resources_record ON hub.fhir_resources (record_id);
CREATE INDEX IF NOT EXISTS fhir_resources_patient ON hub.fhir_resources (workspace, patient_mrn);

CREATE TABLE IF NOT EXISTS hub.events (
    id        bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    record_id uuid NOT NULL REFERENCES hub.records (id) ON DELETE CASCADE,
    at        timestamptz NOT NULL DEFAULT clock_timestamp(),
    what      text NOT NULL,                       -- A status, or "edited"
    who       text NOT NULL,                       -- "hub", "airflow", "dbt", or the person's role
    detail    jsonb NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS events_record ON hub.events (record_id, id);

CREATE TABLE IF NOT EXISTS hub.runs (
    id          text PRIMARY KEY,                  -- Airflow's run id with the DAG's name before it
    dag         text NOT NULL,
    kind        text,
    status      text NOT NULL CHECK (status IN ('running', 'success', 'failed')),
    step        text NOT NULL DEFAULT '',
    counts      jsonb NOT NULL DEFAULT '{}',
    started_at  timestamptz NOT NULL DEFAULT now(),
    finished_at timestamptz
);
CREATE INDEX IF NOT EXISTS runs_newest ON hub.runs (started_at DESC);

CREATE TABLE IF NOT EXISTS hub.checks (
    run_id   text NOT NULL REFERENCES hub.runs (id) ON DELETE CASCADE,
    round    integer NOT NULL,                     -- 1: before the quarantine, 2: after it
    name     text NOT NULL,
    words    text NOT NULL,
    status   text NOT NULL CHECK (status IN ('pass', 'warn', 'fail')),
    failures integer NOT NULL DEFAULT 0,
    at       timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (run_id, round, name)
);
