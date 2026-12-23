// One run: the totals for each measure, and its conversations, all of them or only those that failed.
import { linkButton } from '../components/patient/Panel';
import Against from './Against';
import { fetchExperimentRun, fetchExperiments } from './api';
import { NotCounted, Provenance, RunBadges, RunningNotice } from './experimentBits';
import { PACE, percent } from './experimentFormat';
import { money, seconds } from './format';
import { experimentHref, experimentRunHref, experimentSessionHref, experimentsHref } from './route';
import { targetsOf, type TargetsById } from './targets';
import type { ExperimentRun, ExperimentSession, Measure } from './types';
import { Back, Badge, DataTable, ErrorNote, Loading, Notice, Panel } from './ui';
import useLoad from './useLoad';

const failed = (session: ExperimentSession, measure?: string): boolean =>
  measure ? session.results[measure]?.success === false : Object.values(session.results).some((r) => r.success === false);

function filters(measures: Measure[]) {
  return [
    { id: 'all', label: 'All', keep: () => true },
    { id: 'failures', label: 'Any failure', keep: (s: ExperimentSession) => failed(s) },
    ...measures.map((m) => ({ id: m.id, label: `Failed “${m.title}”`, keep: (s: ExperimentSession) => failed(s, m.id) })),
    { id: 'no-answer', label: 'No answer', keep: (s: ExperimentSession) => s.state === 'failed' },
  ];
}

function Verdicts({ session, measures }: { session: ExperimentSession; measures: Measure[] }) {
  if (session.state === 'failed') return <Badge tone="warn">No answer, so left out of the rates</Badge>;
  if (session.state !== 'done') return <Badge tone="info">{session.state === 'asking' ? 'Being asked' : 'Will be tried again'}</Badge>;
  return (
    <span className="flex flex-wrap gap-2">
      {measures.filter((m) => session.results[m.id]).map((m) => {
        const { success } = session.results[m.id];
        return (
          <Badge key={m.id} tone={success === null ? 'plain' : success ? 'good' : 'bad'}>
            <span aria-hidden="true">{success === null ? '– ' : success ? '✓ ' : '✗ '}</span>
            {m.title}: {success === null ? 'not judged' : success ? 'passed' : 'failed'}
          </Badge>
        );
      })}
    </span>
  );
}

// The rate comes right after the name, so a phone shows it without scrolling sideways
function Totals({ run, targets }: { run: ExperimentRun; targets: TargetsById }) {
  // Columns 4 and 5 are left out on a phone
  return (
    <div className="max-sm:[&_td:nth-of-type(3)]:hidden max-sm:[&_td:nth-of-type(4)]:hidden max-sm:[&_th:nth-child(4)]:hidden max-sm:[&_th:nth-child(5)]:hidden">
    <DataTable caption="Totals for each measure" columns={['Measure', 'Rate', 'Likely range', 'Successes', 'Failures', 'Not judged']}>
      {run.measures.map((m) => (
        <tr key={m.id}>
          <th scope="row" className="min-w-40 py-2 pr-4 text-left align-top font-normal">
            <span className="block font-medium text-gray-900">{m.title}</span>
            <span className="hidden min-w-48 text-gray-600 sm:block">{m.success}</span>
            <Against run={run} measure={m} targets={targets[m.id]} />
          </th>
          <td className="font-semibold tabular-nums">
            {m.rate === null ? 'Nothing to count' : (
              <>
                <span className="block whitespace-nowrap">{percent(m.rate)}</span>
                <span className="block whitespace-nowrap font-normal">{m.successes} of {m.successes + m.failures}</span>
              </>
            )}
          </td>
          <td className="tabular-nums">{m.low === null || m.high === null ? '–' : `${percent(m.low)} to ${percent(m.high)}`}</td>
          {/* A phone has no room for these, and the counts under the rate say the same */}
          <td className="tabular-nums">{m.successes}</td>
          <td className="tabular-nums">{m.failures}</td>
          <td className="tabular-nums">{m.not_judged}</td>
        </tr>
      ))}
    </DataTable>
    </div>
  );
}

export default function ExperimentRunPage({ id, show }: { id: string; show: string }) {
  const { data, error, stalled, reload } = useLoad(
    `experiment-run/${id}`, () => fetchExperimentRun(id), (found) => found?.run.state === 'running', PACE,
  );
  // The acceptable values and targets come with the experiments. Without them the totals still show
  const { data: experiments } = useLoad('experiment-targets', fetchExperiments);
  if (!data) {
    return (
      <>
        <Back href={experimentsHref}>All experiments</Back>
        {error ? <ErrorNote error={error} doing="find" onRetry={reload} /> : <Loading what="the run" />}
      </>
    );
  }
  const { run, sessions } = data;
  const targets = targetsOf(experiments?.items.find((e) => e.id === run.experiment)?.measures ?? []);
  const choices = filters(run.measures);
  const chosen = choices.find((c) => c.id === show) ?? choices[0];
  const listed = sessions.filter(chosen.keep);
  const settings = Object.entries(run.versions.model_settings).map(([k, v]) => `${k} ${v}`).join(', ');
  const providers = Object.entries(run.providers).map(([name, n]) => `${name} (${n})`).join(', ');

  return (
    <>
      <Back href={experimentHref(run.experiment)}>All runs of this experiment</Back>
      {error && <ErrorNote error={error} doing="find" onRetry={reload} />}
      <div>
        <h3 className="text-xl font-semibold text-gray-900">Run of {new Date(run.started_at).toLocaleString('en-US', { dateStyle: 'medium', timeStyle: 'short' })}</h3>
        <p className="mt-1 text-gray-700">{run.part_title}, {run.sessions_planned} sessions</p>
        <div className="mt-2"><RunBadges run={run} /></div>
      </div>
      {run.state === 'running' && <RunningNotice run={run} stalled={stalled} onReload={reload} />}
      {run.state === 'incomplete' && (
        <Notice tone="warn">
          This run stopped before the end, so it doesn’t count.
          {run.can_continue ? ' The owner can still go on with it.' : ` It can’t go on. ${run.why_not_continue ?? ''}`}
        </Notice>
      )}
      <NotCounted run={run} />
      <Provenance run={run} />

      <Panel heading="h3" id="totals" title="Totals">
        <Totals run={run} targets={targets} />
        <p className="mt-2 text-sm text-gray-600">
          The range is where the true rate probably lies, 95 times in 100. Questions without an answer are left out.
        </p>
        <dl className="mt-4 grid gap-x-4 gap-y-1 text-sm sm:grid-cols-[max-content_1fr]">
          {[
            ['Model', `${run.real_model ? run.versions.model : 'None: a script'}${settings ? ` (${settings})` : ''}`],
            ['Answered by', providers || 'Nothing answered yet'],
            ['Versions', `app ${run.versions.app}, prompt ${run.versions.prompt ?? run.versions.prompt_fingerprint}, questions ${run.versions.questions}, judging ${run.versions.judge}`],
            ['Cost', `${money(run.cost_usd)}${run.cost_estimated ? ' (estimated)' : ''}`],
            ['Median time for an answer', run.median_seconds === null ? 'None yet' : seconds(run.median_seconds)],
            ['Time working', seconds(run.working_seconds)],
          ].map(([name, value]) => (
            <div key={name} className="contents">
              <dt className="text-gray-600">{name}</dt>
              <dd className="mb-1 break-words text-gray-900 sm:mb-0">{value}</dd>
            </div>
          ))}
        </dl>
      </Panel>

      <Panel heading="h3" id="sessions" title="Sessions">
        <nav aria-label="Which sessions to show" className="mb-3 flex flex-wrap gap-2">
          {choices.map((c) => (
            <a
              key={c.id}
              href={experimentRunHref(run.id, c.id)}
              aria-current={c === chosen ? 'true' : undefined}
              className={`rounded-full border px-3 py-1 text-sm focus-visible:outline-3 focus-visible:outline-offset-2 focus-visible:outline-blue-300 ${
                c === chosen ? 'border-blue-600 bg-blue-50 font-semibold text-blue-900' : 'border-gray-300 text-gray-800 hover:bg-gray-50'
              }`}
            >
              {c.label} ({sessions.filter(c.keep).length})
            </a>
          ))}
        </nav>
        {listed.length === 0
          ? <p className="text-sm text-gray-700">{sessions.length === 0 ? 'No question has been asked yet.' : 'No session is like that.'}</p>
          : (
            <ol aria-label="Sessions" className="divide-y divide-gray-100">
              {listed.map((s) => (
                <li key={s.id} className="space-y-1.5 py-3">
                  <p className="wrap-anywhere">
                    <a className={linkButton} href={experimentSessionHref(run.id, s.n)}>{s.n}. {s.question}</a>
                    <span className="ml-2 inline-block text-sm text-gray-600">{s.patient}</span>
                  </p>
                  <Verdicts session={s} measures={run.measures} />
                </li>
              ))}
            </ol>
          )}
      </Panel>
    </>
  );
}
