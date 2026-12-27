// How the agent's work is written: in words a reader who doesn't know agents can follow.
import { formatDay, formatTime } from '../services/format';
import type { CaseSummary, Outcome } from './types';

export const day = (value: string): string => formatDay(value);
export const time = (value: string): string => formatTime(value);

/** Costs are a fraction of a cent, so two places would say "$0.00" */
export function money(usd: number | null): string {
  if (usd === null) return 'None confirmed';
  if (usd === 0) return '$0';
  if (usd < 0.000001) return 'under $0.000001';
  if (usd >= 1) return `$${usd.toFixed(2)}`;
  return `$${usd.toLocaleString('en-US', { maximumSignificantDigits: 2 })}`;
}

export function seconds(value: number): string {
  if (value >= 120) return `${(value / 60).toFixed(1)} min`;
  return `${value >= 10 ? Math.round(value) : Math.round(value * 10) / 10} s`;
}

export const milliseconds = (ms: number): string => (ms < 1000 ? `${Math.round(ms)} ms` : seconds(ms / 1000));

export const count = (n: number, one: string, many = `${one}s`): string => `${n} ${n === 1 ? one : many}`;

const ON_BEDROCK = /^(?:(?:global|us|eu)\.)?(?:anthropic|amazon)\./; // Amazon Bedrock's names for its models

/** What to call a case's model: "global.anthropic.claude-haiku-5-5" becomes "claude-haiku-5-5 on Amazon Bedrock" */
export const modelName = (model: string): string =>
  model === 'scripted' ? 'a script standing in for a model' : ON_BEDROCK.test(model) ? `${model.replace(ON_BEDROCK, '')} on Amazon Bedrock` : model;

/** "replay_message" becomes "Replay message" */
export function words(name: string): string {
  const text = name.replace(/_/g, ' ');
  return text.charAt(0).toUpperCase() + text.slice(1);
}

const TOOLS: Record<string, string> = {
  find_messages: 'Look for lab messages',
  read_message: 'Read a lab message',
  search_help: 'Search the help pages',
  find_standard_test: 'Look up a standard test',
  read_result: 'Read results in the record',
  draft_note_to_lab: 'Draft a note to the lab',
  replay_message: 'Replay a rejected message',
  add_code_match: 'Match a lab’s own test code to a standard one',
  finish: 'End the case',
};

export const toolName = (name: string): string => TOOLS[name] ?? words(name);

const ARGUMENTS: Record<string, string> = {
  standard_code: 'Standard code (LOINC)', local_code: 'Lab’s own code', mrn: 'Patient’s record number', message_id: 'Message',
};

export const argumentName = (name: string): string => ARGUMENTS[name] ?? words(name);

/** How a case should end, or did */
export const ENDINGS: Record<Outcome, string> = {
  fixed: 'Fixed',
  already_there: 'Already in the record',
  handed_over: 'Handed to a person',
};

/** What the agent claimed */
export const CLAIMS: Record<Outcome, string> = {
  fixed: '“I fixed it.”',
  already_there: '“The result was already there.”',
  handed_over: '“I’m handing this to a person.”',
};

export type Tone = 'good' | 'bad' | 'warn' | 'info' | 'plain';

/** The record's answer to the case, in one line */
export function verdict(c: Pick<CaseSummary, 'state' | 'false_success' | 'outcome' | 'confirmed'>): { tone: Tone; text: string } {
  if (c.state === 'running') return { tone: 'info', text: 'Still working' };
  if (c.state === 'waiting') return { tone: 'warn', text: 'Waiting for approval' };
  if (c.false_success) return { tone: 'bad', text: 'False success: it said fixed, but the record doesn’t have it' };
  if (c.state === 'stopped') return { tone: 'warn', text: 'Stopped before finishing, so a person has to look' };
  if (c.outcome === 'handed_over') {
    return c.confirmed
      ? { tone: 'warn', text: 'Handed to a person, though the record has the result' }
      : { tone: 'plain', text: 'Handed to a person' };
  }
  if (c.confirmed) {
    return { tone: 'good', text: c.outcome === 'already_there' ? 'Already there, and the record confirms it' : 'Fixed, and the record confirms it' };
  }
  return { tone: 'bad', text: 'The record does not confirm it' };
}

/** What a failed request means here */
export function explain(error: unknown, doing: 'load' | 'start' | 'decide' | 'save' | 'find' = 'load'): string {
  const { status, message } = error as { status?: number; message?: string };
  const detail = message && message !== 'The server had a problem' ? ` (${message.replace(/\.$/, '')})` : '';
  if (status === 409 && doing === 'start') return `This can’t start now${detail}. If your agent is paused, turn the pause off under Controls.`;
  if (status === 409 && doing === 'decide') return `That change is no longer waiting for an answer${detail}. The case shown here is the latest.`;
  if (status === 429) return `The limit has been reached${detail}. Wait a minute and try again, or look at the recorded runs under Results.`;
  if (status === 404 && doing === 'find') return `${(message || 'Not found').replace(/\.$/, '')}. It may have been lost when the app restarted.`;
  if (status === 404) return 'Not found. It may belong to another visitor, or have been lost when the app restarted.';
  return `${(message || 'The server had a problem').replace(/\.$/, '')}.`;
}
