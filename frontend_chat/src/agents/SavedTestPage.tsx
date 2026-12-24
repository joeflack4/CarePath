// A test case made from a case that went wrong: how that case ended, beside how every version does now.
import { useState, type ReactNode } from 'react';
import { linkButton, primaryButton } from '../components/patient/Panel';
import { fetchTest, runTest } from './api';
import { count, ENDINGS, modelName, money, seconds, time, verdict, words } from './format';
import { caseHref, tryHref } from './route';
import type { Ending, SavedTest } from './types';
import { Back, Badge, DataTable, ErrorNote, Loading, Notice, Panel } from './ui';
import useLoad from './useLoad';

const ROWS: { name: string; value: (e: Ending) => ReactNode }[] = [
  { name: 'Right ending?', value: (e) => (e.model_failed ? 'Unknown' : <Badge tone={e.right ? 'good' : 'bad'}>{e.right ? 'Yes' : 'No'}</Badge>) },
  { name: 'How it ended', value: (e) => (e.model_failed ? 'Cut short, because the model didn’t answer. Try again' : verdict(e).text) },
  { name: 'What went wrong', value: (e) => e.wrong ?? '–' },
  { name: 'What the record shows', value: (e) => e.check ?? '–' },
  { name: 'The agent’s closing words', value: (e) => e.summary ?? '–' },
  { name: 'Work', value: (e) => `${count(e.model_calls, 'call')} to the model, ${seconds(e.seconds)}, ${money(e.cost_usd)}` },
  { name: 'Exact version and model', value: (e) => `${e.agent_version ?? `version ${e.version}`}, ${modelName(e.model)}` },
];

function Endings({ test }: { test: SavedTest }) {
  const columns = [{ title: `Your case, version ${test.before.version}`, ending: test.before },
    ...test.runs.map((run) => ({ title: `Version ${run.version} now`, ending: run }))];
  return (
    <DataTable caption="The endings side by side" columns={['Measure', ...columns.map((c) => c.title)]}>
      {ROWS.map(({ name, value }) => (
        <tr key={name}>
          <th scope="row" className="py-2 pr-4 text-left align-top font-normal text-gray-700">{name}</th>
          {columns.map((c) => <td key={c.title} className="min-w-44 align-top text-sm break-words">{value(c.ending)}</td>)}
        </tr>
      ))}
    </DataTable>
  );
}

export default function SavedTestPage({ id }: { id: string }) {
  const { data, error, reload } = useLoad(`test/${id}`, () => fetchTest(id));
  const [running, setRunning] = useState(false);
  const [problem, setProblem] = useState<unknown>(null);

  async function run() {
    setRunning(true);
    setProblem(null);
    try {
      await runTest(id);
      reload();
    } catch (e) {
      setProblem(e);
    }
    setRunning(false);
  }

  if (!data) {
    return (
      <>
        <Back href={tryHref}>Try it</Back>
        {error ? <ErrorNote error={error} onRetry={reload} /> : <Loading what="the test case" />}
      </>
    );
  }
  return (
    <>
      <Back href={tryHref}>Try it</Back>
      <header>
        <h3 className="text-xl font-semibold text-gray-900">Test case: {data.title}</h3>
        <p className="mt-1 text-sm text-gray-700">
          Made from <a className={linkButton} href={caseHref(data.case_id)}>your case that went wrong</a>. It should end: <strong>{ENDINGS[data.expected].toLowerCase()}</strong>.
        </p>
        {data.planted_fault && <p className="mt-2"><Badge tone="warn">Planted fault: {words(data.planted_fault)}</Badge></p>}
      </header>
      <Panel heading="h4" id="request" title="The clinic asked">
        <blockquote className="border-l-4 border-gray-300 pl-3 text-gray-900">{data.request}</blockquote>
      </Panel>
      <Panel heading="h4" id="endings" title="Side by side">
        <p className="mb-3 max-w-prose text-sm text-gray-700">
          Each version gets the same problem in a throwaway copy of the data, so nothing real changes. A script gives the answers that you gave in your case.
        </p>
        <Endings test={data} />
        <div className="mt-4 space-y-2">
          <button type="button" className={primaryButton} disabled={running} onClick={() => void run()}>
            {running ? 'Running…' : data.ran_at ? 'Run on both versions again' : 'Run on both versions'}
          </button>
          <p role="status" className="text-sm text-gray-600">
            {running ? 'Both versions are at work. This takes about 10 seconds.' : data.ran_at ? `Last run ${time(data.ran_at)}.` : 'Not run yet. It counts as two cases.'}
          </p>
          {problem !== null && <ErrorNote error={problem} doing="start" />}
        </div>
      </Panel>
      <Notice tone="plain">One run is one try: a model can do better or worse the next time.</Notice>
    </>
  );
}
