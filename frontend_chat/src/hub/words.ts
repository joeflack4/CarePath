// What the hub's codes are called on the page.
import type { Tone } from '../agents/format';
import type { Kind, Status, Summary } from './types';

export const KINDS: Kind[] = ['hl7', 'eligibility', 'claim'];

export const KIND: Record<Kind, { name: string; format: string }> = {
  hl7: { name: 'Lab results', format: 'HL7 v2' },
  eligibility: { name: 'Eligibility', format: 'CSV' },
  claim: { name: 'Claims', format: 'X12-style' },
};

export const STATUS: Record<Status, { label: string; mark: string; tone: Tone }> = {
  received: { label: 'Received', mark: '…', tone: 'info' },
  queued: { label: 'Waiting in Kafka', mark: '…', tone: 'info' },
  consumed: { label: 'Being checked', mark: '…', tone: 'info' },
  valid: { label: 'Checked', mark: '…', tone: 'info' },
  mapped: { label: 'Mapped to FHIR', mark: '…', tone: 'info' },
  loaded: { label: 'Loaded', mark: '✓', tone: 'good' },
  rejected: { label: 'Rejected', mark: '✕', tone: 'bad' },
  duplicate: { label: 'Duplicate', mark: '=', tone: 'plain' },
  replayed: { label: 'Replaced by a new try', mark: '↻', tone: 'plain' },
  dismissed: { label: 'Not being fixed', mark: '–', tone: 'plain' },
};

/** Still on its way */
export const moving = (status: Status): boolean => ['received', 'queued', 'consumed', 'valid', 'mapped'].includes(status);

export const REJECTED_BY: Record<NonNullable<Summary['rejected_by']>, string> = {
  validate: 'The checks on this record rejected it.',
  load: 'It was rejected while being loaded.',
  dbt: 'A dbt test, which compares records with each other, rejected it.',
};

export const hubHref = '#hub';
export const pipelineHref = '#hub/pipeline';
export const recordHref = (id: string) => `#hub/record/${encodeURIComponent(id)}`;
