// Small things the experiment pages compute.
import type { ExperimentRun } from './types';

export const percent = (rate: number): string => `${Math.round(rate * 100)}%`;

export const progress = (run: ExperimentRun): string =>
  `${run.sessions_done + run.sessions_failed} of ${run.sessions_planned} questions done`;

/** A run may take longer than the usual limit for asking again. It ends by itself or goes quiet */
export const PACE = { everyMs: 3000, giveUpMs: 30 * 60 * 1000 };
