// One result beside what is acceptable and what we aim for, in words.
import { standing, valuesText, type Counted } from './targets';
import type { ExperimentRun, Targets } from './types';
import { Badge } from './ui';

export default function Against({ run, measure, targets }: {
  run: Pick<ExperimentRun, 'counted' | 'real_model'>; measure: Counted & { questions?: number }; targets?: Targets | null;
}) {
  if (!targets) return null;
  const found = standing(run, measure, targets);
  return (
    <span className="mt-0.5 block text-sm text-gray-600">
      {found && <><Badge tone={found.tone}>{found.label}</Badge>{' '}</>}
      {valuesText(targets)}
      {found?.notes.map((note) => <span key={note} className="block">{note}</span>)}
    </span>
  );
}
