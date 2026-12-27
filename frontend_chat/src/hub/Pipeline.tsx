// Behind the steps: Kafka's topics, Airflow's runs and dbt's tests.
import { useState } from 'react';
import { Badge, DataTable, Notice, Panel } from '../agents/ui';
import { count, type Tone } from '../agents/format';
import { linkButton } from '../components/patient/Panel';
import { formatTime } from '../services/format';
import { hubUrl } from './api';
import { asLines } from './text';
import type { Check, Message, Overview, Run, Status } from './types';
import usePoll from './usePoll';
import { KIND, moving, recordHref } from './words';

const RUN: Record<Run['status'], { label: string; tone: Tone }> = {
  running: { label: '… Running', tone: 'info' },
  success: { label: '✓ Done', tone: 'good' },
  failed: { label: '✕ Failed', tone: 'bad' },
};
const CHECK: Record<Check['status'], { label: string; tone: Tone }> = {
  pass: { label: '✓ Pass', tone: 'good' },
  warn: { label: '! Warn', tone: 'warn' },
  fail: { label: '✕ Fail', tone: 'bad' },
};

const counted = (counts: Run['counts']) =>
  Object.entries(counts).map(([name, n]) => `${name.replace(/_/g, ' ')}: ${typeof n === 'number' || typeof n === 'string' ? n : JSON.stringify(n)}`).join(', ');

export default function Pipeline({ overview, wake }: { overview: Overview; wake: number }) {
  const [chosen, setChosen] = useState('');
  const topic = chosen || (overview.topics.find((t) => t.messages > 0) ?? overview.topics[0])?.name || 'intake.hl7';

  return (
    <>
      <Panel id="hub-topics" title="Kafka topics">
        <p className="mb-3 text-sm text-gray-600">The topics’ totals and the runs below are everyone’s. The messages are only yours.</p>
        <DataTable caption="Kafka topics" columns={['Topic', 'Holds', 'Messages', 'Waiting']}>
          {overview.topics.map((t) => (
            <tr key={t.name}>
              <td className="font-mono">{t.name}</td><td>{KIND[t.kind]?.name}</td>
              <td className="tabular-nums">{t.messages}</td><td className="tabular-nums">{t.waiting}</td>
            </tr>
          ))}
        </DataTable>
        <div className="mt-5">
          <label className="text-sm text-gray-700">
            <span className="block font-medium">Newest messages in</span>
            <select className="rounded-lg border border-gray-300 bg-white px-3 py-2 font-mono text-sm focus-visible:outline-3 focus-visible:outline-blue-300" value={topic} onChange={(event) => setChosen(event.target.value)}>
              {overview.topics.map((t) => <option key={t.name} value={t.name}>{t.name}</option>)}
            </select>
          </label>
          <Messages key={topic} topic={topic} wake={wake} busy={overview.topics.some((t) => t.waiting > 0) || overview.runs.some((r) => r.status === 'running') || Object.values(overview.counts).some((of) => Object.keys(of ?? {}).some((s) => moving(s as Status)))} />
        </div>
      </Panel>

      <Panel id="hub-runs" title="Airflow runs">
        {overview.runs.length === 0 ? <p className="text-sm text-gray-700">No runs yet. One starts when a topic has something new.</p> : (
          <DataTable caption="Recent Airflow runs" columns={['Started', 'DAG', 'Status', 'Step', 'Counts']}>
            {overview.runs.map((run) => (
              <tr key={run.id}>
                <td className="whitespace-nowrap">{formatTime(run.started_at)}</td>
                <td className="font-mono">{run.dag}</td>
                <td className="whitespace-nowrap"><Badge tone={RUN[run.status].tone}>{RUN[run.status].label}</Badge></td>
                <td>{run.step || (run.status === 'running' ? 'Starting' : '')}</td>
                <td className="min-w-48">{counted(run.counts)}</td>
              </tr>
            ))}
          </DataTable>
        )}
      </Panel>

      <Panel id="hub-checks" title="dbt tests">
        {!overview.checks?.tests.length ? <p className="text-sm text-gray-700">Not run yet. They run after something is loaded.</p> : (
          <>
            {overview.checks.at && <p className="mb-2 text-sm text-gray-600">Last run {formatTime(overview.checks.at)}, on everyone’s records. A record that fails is taken out and rejected, and then the tests run again.</p>}
            <ul className="divide-y divide-gray-100 text-sm">
              {[...overview.checks.tests].sort((a, b) => weight(b) - weight(a)).map((test) => (
                <li key={test.name} className="flex flex-wrap items-center gap-x-3 gap-y-1 py-2">
                  <Badge tone={CHECK[test.status].tone}>{CHECK[test.status].label}</Badge>
                  <span className="min-w-0 flex-1 basis-48 text-gray-900">{test.words}</span>
                  <span className={test.found && test.status === 'pass' ? 'font-medium text-gray-900 tabular-nums' : 'text-gray-600 tabular-nums'}>
                    {test.found && test.status === 'pass' ? `${count(test.found, 'row')} failed it and ${test.found === 1 ? 'was' : 'were'} taken out` : `${count(test.failures, 'row')} failed it`}
                  </span>
                </li>
              ))}
            </ul>
          </>
        )}
      </Panel>
    </>
  );
}

// What found something goes first
const weight = (test: Check) => (test.status === 'fail' ? 3 : test.status === 'warn' ? 2 : test.found ? 1 : 0);

function Messages({ topic, wake, busy }: { topic: string; wake: number; busy: boolean }) {
  const { data, error } = usePoll<{ messages: Message[] }>(hubUrl(`/topics/${topic}/messages`, { limit: 5 }), () => busy, wake);
  if (error && !data) return <div className="mt-3"><Notice tone="bad" role="alert">The messages could not be read: {error}</Notice></div>;
  if (!data) return <p role="status" className="mt-3 text-sm text-gray-600">Reading from Kafka…</p>;
  if (data.messages.length === 0) return <p className="mt-3 text-sm text-gray-700">Nothing of yours is in this topic.</p>;
  return (
    <ul aria-label={`Messages in ${topic}`} className="mt-3 space-y-3">
      {data.messages.map((m) => (
        <li key={`${m.partition}-${m.offset}`} className="min-w-0 rounded-lg border border-gray-200 p-3 text-sm">
          <p className="flex flex-wrap gap-x-3 gap-y-1 text-gray-700">
            <span>Partition {m.partition}, offset {m.offset}</span>
            <time dateTime={m.at}>{formatTime(m.at)}</time>
            <a className={linkButton} href={recordHref(m.record_id)}>Open the record</a>
          </p>
          <p className="mt-1 font-mono text-xs break-all text-gray-600">Key {m.key}</p>
          <pre tabIndex={0} aria-label="Message text" className="mt-2 max-h-32 overflow-auto rounded bg-gray-50 p-2 font-mono text-xs text-gray-900">{asLines(m.raw, m.raw.startsWith('ISA') ? 'claim' : 'hl7').text}</pre>
        </li>
      ))}
    </ul>
  );
}
