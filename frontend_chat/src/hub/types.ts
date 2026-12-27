// The data hub's answers, as in docs/design-data-hub.md.
export type Kind = 'hl7' | 'eligibility' | 'claim';
export type Status = 'received' | 'queued' | 'consumed' | 'valid' | 'mapped' | 'loaded' | 'rejected' | 'duplicate' | 'replayed' | 'dismissed';

export interface Reason { where: string; text: string }

export interface Summary {
  id: string;
  kind: Kind;
  status: Status;
  summary: string;
  file_name: string | null;
  line: number;
  reasons: Reason[];
  warnings: Reason[];
  rejected_by: 'validate' | 'load' | 'dbt' | null;
  attempt: number;
  replay_of: string | null;
  replaced_by: string | null;
  run_id: string | null;
  topic: string | null;
  partition: number | null;
  offset: number | null;
  received_at: string;
  updated_at: string;
}

export interface Event { at: string; what: string; who: string; detail: Record<string, unknown> | string | null }
export interface Attempt { id: string; attempt: number; status: Status; received_at: string }
export interface FhirResource { resourceType?: string; id?: string }

export interface Full extends Summary {
  raw: string;
  resources: FhirResource[] | null;
  events: Event[];
  attempts: Attempt[];
}

export interface Topic { name: string; kind: Kind; messages: number; waiting: number }
export interface Run {
  id: string; dag: string; kind: Kind | null; status: 'running' | 'success' | 'failed';
  started_at: string; finished_at: string | null; counts: Record<string, unknown>; step: string;
}
export interface Check { name: string; words: string; status: 'pass' | 'warn' | 'fail'; failures: number; found?: number }

export interface Overview {
  ready: { database: boolean; kafka: boolean; airflow: boolean };
  counts: Partial<Record<Kind, Partial<Record<Status, number>>>>;
  topics: Topic[];
  runs: Run[];
  checks: { at: string | null; passed: number; failed: number; warned: number; tests: Check[] } | null;
}

export interface Message { partition: number; offset: number; at: string; key: string; record_id: string; raw: string }
export interface Sent { file_id: string; kind: Kind; records: string[] }
