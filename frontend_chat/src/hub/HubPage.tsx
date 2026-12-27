// The Data hub tab, for the admin: health data from outside goes in, and a person fixes what was rejected.
import { useCallback, useEffect, useRef, useState } from 'react';
import { Notice } from '../agents/ui';
import { linkButton } from '../components/patient/Panel';
import useLive from '../services/useLive';
import { hubUrl } from './api';
import Pipeline from './Pipeline';
import RecordPage from './RecordPage';
import Records, { type Filter } from './Records';
import Send from './Send';
import Strip from './Strip';
import type { Overview } from './types';
import { hubHref, pipelineHref } from './words';

const STARTING = 'Kafka and Airflow are starting, about a minute.';

export default function HubPage({ path }: { path: string }) {
  const [view, id = ''] = path.split('/');
  const record = view === 'record' && id ? decodeURIComponent(id) : null;
  const pipeline = view === 'pipeline';
  const { data: overview, error, paused, resume } = useLive(hubUrl('/overview')) as {
    data: Overview | null; error: string | null; paused: boolean; resume: () => void;
  };
  const [filter, setFilter] = useState<Filter>({ kind: '', status: 'rejected' });
  const showAll = useCallback(() => setFilter({ kind: '', status: '' }), []);
  const box = useRef<HTMLDivElement>(null);
  const shown = useRef(path);

  // Another page inside the tab: start at its top, and tell a screen reader
  useEffect(() => {
    if (shown.current === path) return;
    shown.current = path;
    window.scrollTo(0, 0);
    box.current?.focus({ preventScroll: true });
  }, [path]);

  const starting = overview && !(overview.ready.kafka && overview.ready.airflow);

  return (
    <div className="space-y-5">
      <header>
        <h2 className="text-2xl font-bold text-gray-900">Data hub</h2>
        <p className="mt-1 max-w-prose text-gray-700">
          Lab results, insurance eligibility and claims come in as files, go through Kafka and Airflow into a FHIR database, and a person fixes what was rejected.
        </p>
        <p className="mt-1 text-sm font-medium text-gray-900">All data here is made up. Don’t upload real patient data.</p>
      </header>
      <nav aria-label="Data hub pages" className="flex flex-wrap gap-2">
        {[{ href: hubHref, label: 'Records', current: !pipeline }, { href: pipelineHref, label: 'Pipeline', current: pipeline }].map((s) => (
          <a
            key={s.href}
            href={s.href}
            aria-current={s.current ? 'page' : undefined}
            className={`rounded-full border px-4 py-1.5 text-sm font-medium focus-visible:outline-3 focus-visible:outline-offset-2 focus-visible:outline-blue-300 ${
              s.current ? 'border-blue-600 bg-blue-600 text-white' : 'border-gray-300 bg-white text-gray-800 hover:bg-gray-50'
            }`}
          >
            {s.label}
          </a>
        ))}
      </nav>
      <div role="status" className={starting || (!overview && !error) ? '' : 'sr-only'}>
        {!overview && !error && <Notice>Waking the data hub. {STARTING}</Notice>}
        {starting && <Notice tone="warn">{overview.ready.database ? STARTING : 'The database is not answering yet.'} What you send now is kept, and moves on once they’re up.</Notice>}
      </div>
      {error && <Notice tone="bad" role="alert">{error}</Notice>}
      {paused && <p className="text-sm text-gray-700">Live updates paused. <button type="button" className={linkButton} onClick={resume}>Resume</button></p>}

      <div ref={box} tabIndex={-1} role="region" aria-label={record ? 'One record' : pipeline ? 'Pipeline' : 'Record list'} className="min-w-0 space-y-5 outline-none">
        {record ? <RecordPage key={record} id={record} /> : pipeline ? overview && <Pipeline overview={overview} /> : (
          <>
            {overview && <Strip overview={overview} />}
            <Send onSent={showAll} />
            <Records filter={filter} onFilter={setFilter} />
          </>
        )}
      </div>
    </div>
  );
}
