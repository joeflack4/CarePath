// The way of a record, as five steps with what is at each of them now. One row for each kind.
import { Panel } from '../agents/ui';
import type { Kind, Overview, Status } from './types';
import { KIND, KINDS } from './words';

const STEPS = ['Received', 'Kafka', 'Checked and mapped', 'Loaded', 'Tested by dbt'];
const GRID = 'sm:grid sm:grid-cols-[9rem_repeat(4,minmax(0,1fr))] sm:gap-2';

function numbers(counts: Overview['counts'], kind: Kind) {
  const of = counts[kind] ?? {};
  const sum = (...statuses: Status[]) => statuses.reduce((n, s) => n + (of[s] ?? 0), 0);
  return {
    all: Object.values(of).reduce((n, v) => n + (v ?? 0), 0),
    waiting: sum('received', 'queued'),
    working: sum('consumed'),
    passed: sum('valid', 'mapped', 'loaded', 'duplicate'),
    loaded: sum('loaded'),
    rejected: sum('rejected'),
    duplicate: sum('duplicate'),
  };
}

function Cell({ step, value, unit, note }: { step: string; value: number; unit: string; note?: string }) {
  return (
    <li className="flex items-baseline justify-between gap-3 rounded-lg bg-gray-50 px-3 py-1.5 sm:block sm:py-2">
      <span className="text-sm text-gray-600 sm:sr-only">{step}</span>
      <span className="text-right sm:block sm:text-left">
        <span className="text-xl font-semibold tabular-nums text-gray-900">{value}</span>{' '}
        <span className="text-sm text-gray-600">{unit}</span>
        {note && <span className="block text-sm font-medium text-gray-800">{note}</span>}
      </span>
    </li>
  );
}

export default function Strip({ overview }: { overview: Overview }) {
  const checks = overview.checks;
  const ran = checks && checks.at;
  return (
    <Panel id="hub-way" title="The way of a record">
      <div className="lg:flex lg:gap-2">
        <div className="min-w-0 flex-1 space-y-3 sm:space-y-2">
          <div aria-hidden="true" className={`hidden text-sm font-medium text-gray-700 ${GRID}`}>
            <span />
            {STEPS.slice(0, 4).map((step, i) => <span key={step} className="px-3">{i + 1}. {step}</span>)}
          </div>
          {KINDS.map((kind) => {
            const n = numbers(overview.counts, kind);
            return (
              <div key={kind} role="group" aria-label={KIND[kind].name} className={GRID}>
                <p className="mb-1 self-center font-medium text-gray-900 sm:mb-0">
                  {KIND[kind].name} <span className="text-sm font-normal text-gray-600 sm:block">{KIND[kind].format}</span>
                </p>
                <ol className="space-y-1 sm:col-span-4 sm:grid sm:grid-cols-4 sm:gap-2 sm:space-y-0">
                  <Cell step="Received" value={n.all} unit="sent in" />
                  <Cell step="Kafka" value={n.waiting} unit="waiting" />
                  <Cell step="Checked and mapped" value={n.passed} unit="passed" note={[n.working && `${n.working} being checked`, n.rejected && `✕ ${n.rejected} rejected`].filter(Boolean).join(', ') || undefined} />
                  <Cell step="Loaded" value={n.loaded} unit="stored" note={n.duplicate ? `= ${n.duplicate} duplicate${n.duplicate === 1 ? '' : 's'}` : undefined} />
                </ol>
              </div>
            );
          })}
        </div>
        <div role="group" aria-label="Tested by dbt" className="mt-3 rounded-lg border border-gray-200 px-3 py-2 lg:mt-0 lg:w-40">
          <p className="text-sm font-medium text-gray-700"><span aria-hidden="true">5. </span>Tested by dbt</p>
          {ran ? (
            <ul className="mt-1 flex flex-wrap gap-x-4 text-sm text-gray-900 lg:block">
              <li><strong className="text-xl tabular-nums">{checks.passed}</strong> passed</li>
              <li><span aria-hidden="true">! </span>{checks.warned} warning{checks.warned === 1 ? '' : 's'}</li>
              <li><span aria-hidden="true">✕ </span>{checks.failed} failed</li>
            </ul>
          ) : <p className="mt-1 text-sm text-gray-600">Not run yet.</p>}
        </div>
      </div>
    </Panel>
  );
}
