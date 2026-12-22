// What the chart over time draws: which runs, and where something changed between two of them.
import type { ExperimentRun } from './types';

export const RANGES = [
  { id: '7d', label: 'Last 7 days', days: 7 },
  { id: '1m', label: 'Last month', days: 30 },
  { id: '3m', label: 'Last 3 months', days: 91 },
  { id: 'all', label: 'All time', days: null },
] as const;
export type RangeId = (typeof RANGES)[number]['id'];

const DAY = 86400000;

/** The counted runs of one part, oldest first. Mock runs only where there are no real ones */
export function drawable(runs: ExperimentRun[], part: string) {
  const mine = runs.filter((r) => r.part === part);
  const counted = mine.filter((r) => r.counted);
  const real = counted.filter((r) => r.real_model);
  return {
    runs: (real.length ? real : counted).slice().sort((a, b) => Date.parse(a.started_at) - Date.parse(b.started_at)),
    mock: real.length === 0 && counted.length > 0,
    mockLeftOut: real.length ? counted.length - real.length : 0,
    notCounted: mine.length - counted.length,
  };
}

export function within(runs: ExperimentRun[], range: RangeId, now: number): ExperimentRun[] {
  const { days } = RANGES.find((r) => r.id === range)!;
  return days === null ? runs : runs.filter((r) => Date.parse(r.started_at) >= now - days * DAY);
}

/** The first and last moment across the chart */
export function span(runs: ExperimentRun[], range: RangeId, now: number): [number, number] {
  const { days } = RANGES.find((r) => r.id === range)!;
  const times = runs.map((r) => Date.parse(r.started_at));
  const [from, to] = days === null ? [times[0], times[times.length - 1]] : [now - days * DAY, Math.max(now, ...times)];
  const pad = to > from ? (to - from) * 0.04 : DAY;
  return [from - pad, to + pad];
}

/** What is different in a run from the one before it, in words */
export function changes(before: ExperimentRun, after: ExperimentRun): string[] {
  const [a, b] = [before.versions, after.versions];
  const found: string[] = [];
  if (before.series !== after.series) found.push('new version of the questions or the judging, so the lines aren’t joined');
  if (a.prompt !== b.prompt || a.prompt_fingerprint !== b.prompt_fingerprint) {
    found.push(`new prompt (${a.prompt ?? a.prompt_fingerprint} to ${b.prompt ?? b.prompt_fingerprint})`);
  }
  if (a.model !== b.model) found.push(`new model (${a.model} to ${b.model})`);
  else if (JSON.stringify(a.model_settings) !== JSON.stringify(b.model_settings)) found.push('new model settings');
  if (a.app !== b.app) found.push(`new app version (${b.app})`);
  return found;
}
