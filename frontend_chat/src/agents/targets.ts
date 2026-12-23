// A measure's acceptable value and target (agent-metrics.yaml, sent by the API), and where one run's result stands.
import { percent } from './experimentFormat';
import type { Tone } from './format';
import type { ExperimentRun, Measure, MeasureInfo, Targets } from './types';

export type TargetsById = Record<string, Targets>;

export const targetsOf = (measures: MeasureInfo[]): TargetsById =>
  Object.fromEntries(measures.flatMap((m) => (m.targets ? [[m.id, m.targets]] : [])));

export function valuesText({ acceptable, target, better, proposed }: Targets): string {
  const atMost = better === 'lower' ? 'at most ' : '';
  const text = `acceptable ${atMost}${percent(acceptable)}${target === null ? '' : `, target ${atMost}${percent(target)}`}`;
  return proposed ? `Proposed, not approved yet: ${text}` : text.charAt(0).toUpperCase() + text.slice(1);
}

export type Counted = Pick<Measure, 'successes' | 'failures' | 'rate' | 'low' | 'high'>;

export interface Standing {
  tone: Tone;
  label: string;
  notes: string[];
}

/** Null for a run that says nothing: not counted, a mock, or nothing to count */
export function standing(
  run: Pick<ExperimentRun, 'counted' | 'real_model'>, measure: Counted & { questions?: number }, targets: Targets,
): Standing | null {
  const { rate, low, high, successes, failures } = measure;
  if (!run.counted || !run.real_model || rate === null || low === null || high === null) return null;
  const { acceptable, target, better, proposed, min_samples: needed, critical } = targets;
  const meets = (limit: number) => (better === 'higher' ? rate >= limit : rate <= limit);
  if (meets(acceptable)) {
    return target !== null && meets(target)
      ? { tone: 'good', label: proposed ? 'Proposed target reached' : 'Target reached', notes: [] }
      : { tone: 'info', label: proposed ? 'Acceptable, if the proposal stands' : 'Acceptable', notes: [] };
  }
  const notes: string[] = [];
  if (low <= acceptable && acceptable <= high) notes.push(`Chance could explain the miss: the likely range includes ${percent(acceptable)}.`);
  const asked = measure.questions ?? successes + failures; // A repeat isn't a new question
  if (asked < needed && !critical) notes.push(`Only ${asked} questions, and it takes ${needed} to call a result poor.`);
  return { tone: 'bad', label: `${better === 'lower' ? 'Worse than' : 'Below'} ${proposed ? 'the proposed acceptable value' : 'acceptable'}`, notes };
}
