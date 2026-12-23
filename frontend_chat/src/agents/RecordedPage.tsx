// One test that was run before experiments or beside them: its real numbers, with their dates, from the files of those runs.
import { linkButton } from '../components/patient/Panel';
import Against from './Against';
import { fetchRecorded } from './api';
import { count, day, money, seconds } from './format';
import { experimentsHref, resultsHref } from './route';
import type { RecordedMeasure, RecordedRow } from './types';
import { Back, Badge, ErrorNote, Loading, Notice, Panel } from './ui';
import useLoad from './useLoad';

const FILES = 'https://github.com/joeflack4/CarePath/blob/main/';

// A low end that rounds up to 100% would hide that it isn't certain
const low = (rate: number) => `${Math.floor(rate * 100 + 1e-6)}%`;
const high = (rate: number) => `${Math.ceil(rate * 100 - 1e-6)}%`;

function Measured({ measure }: { measure: RecordedMeasure }) {
  if (!measure.recorded) return <span className="text-gray-600">Not recorded</span>;
  const { successes, failures, rate } = measure;
  return (
    <>
      <span className="tabular-nums">
        {rate === null || measure.low === null || measure.high === null ? 'Nothing to count' : (
          <>
            <strong className="font-semibold text-gray-900">{successes} of {successes + failures}</strong>
            {' '}({Math.round(rate * 100)}%, likely {low(measure.low)} to {high(measure.high)})
          </>
        )}
      </span>
      <Against run={{ counted: true, real_model: true }} measure={measure} targets={measure.targets} />
    </>
  );
}

function Row({ row, unit }: { row: RecordedRow; unit: string }) {
  return (
    <li className="min-w-0 space-y-2 rounded-lg border border-gray-200 p-4">
      <h4 className="break-words font-semibold text-gray-900">{row.label}</h4>
      <p className="break-words text-sm text-gray-600">
        {count(row.answers, 'try', 'tries')} with {row.questions} different {unit}. Model: {row.model ?? 'not recorded'}.
        {' '}Cost: {row.cost_usd === null ? 'not recorded' : money(row.cost_usd)}.
        {' '}Median time: {row.median_seconds === null ? 'not recorded' : seconds(row.median_seconds)}.
        {row.failed > 0 && ` ${count(row.failed, 'call')} got no answer.`}
      </p>
      <dl className="grid gap-x-4 gap-y-1 text-sm sm:grid-cols-[minmax(0,14rem)_1fr]">
        {row.measures.map((m) => (
          <div key={m.id} className="contents">
            <dt className="text-gray-700">{m.title}</dt>
            <dd className="mb-2 text-gray-800"><Measured measure={m} /></dd>
          </div>
        ))}
      </dl>
    </li>
  );
}

export default function RecordedPage({ id }: { id: string }) {
  const { data, error, reload } = useLoad('recorded', fetchRecorded);
  const test = data?.items.find((t) => t.id === id);
  return (
    <>
      <Back href={experimentsHref}>All experiments</Back>
      {error && <ErrorNote error={error} onRetry={reload} />}
      {!data && !error && <Loading what="the recorded test" />}
      {data && !test && <Notice>There is no such recorded test.</Notice>}
      {test && (
        <>
          <div>
            <h3 className="text-xl font-semibold text-gray-900">{test.title}</h3>
            <p className="mt-1 max-w-prose text-gray-800">{test.question}</p>
            <p className="mt-2 max-w-prose text-sm text-gray-700"><strong>How it was judged:</strong> {test.judged}</p>
            <p className="mt-2"><Badge tone="info">Recorded test</Badge></p>
          </div>
          <Notice tone="plain">
            <p>
              Real numbers from runs made by hand. They aren’t runs of today’s experiments, so they are in no chart over time. All
              questions and patients are synthetic.
            </p>
            <p className="mt-1">Where the same {test.unit} were tried again, the likely range counts each one once, because a repeat says nothing about new ones.</p>
            {test.id === 'lost-results' && <p className="mt-1"><a className={linkButton} href={resultsHref}>See each case, step by step, under Results</a></p>}
          </Notice>
          {test.groups.map((group, i) => (
            <Panel key={group.title} heading="h3" id={`group-${i}`} title={group.title}>
              <p className="mb-3 text-sm text-gray-700">
                Recorded {day(group.run_at)}. {group.note}{' '}
                <a className={linkButton} href={`${FILES}${group.file}`} target="_blank" rel="noopener noreferrer">
                  Every answer, in the file<span className="sr-only"> of {group.title}</span>
                </a>
              </p>
              <ul aria-label={group.title} className="space-y-3">{group.rows.map((row) => <Row key={row.label} row={row} unit={test.unit} />)}</ul>
            </Panel>
          ))}
        </>
      )}
    </>
  );
}
