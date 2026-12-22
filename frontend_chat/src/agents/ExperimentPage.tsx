// One experiment: what it asks, what its numbers can't show, and all its runs, newest first.
import { linkButton } from '../components/patient/Panel';
import { fetchExperiment } from './api';
import ExperimentChart from './ExperimentChart';
import { About, NotCounted, Rates, RunBadges, RunningNotice } from './experimentBits';
import { PACE } from './experimentFormat';
import { money, seconds, time } from './format';
import { experimentRunHref, experimentsHref } from './route';
import { targetsOf, valuesText, type TargetsById } from './targets';
import type { ExperimentRun } from './types';
import { Back, ErrorNote, Loading, Notice, Panel } from './ui';
import useLoad from './useLoad';

const prompt = (run: ExperimentRun): string =>
  run.versions.prompt === null ? run.versions.prompt_fingerprint : `${run.versions.prompt} (${run.versions.prompt_fingerprint})`;

function Run({ run, targets }: { run: ExperimentRun; targets: TargetsById }) {
  const { versions } = run;
  return (
    <li className="min-w-0 space-y-2 rounded-lg border border-gray-200 p-4">
      <h4 className="font-semibold text-gray-900">
        <a className={linkButton} href={experimentRunHref(run.id)}>Run of {time(run.started_at)}</a>
        <span className="ml-2 text-sm font-normal text-gray-600">{run.part_title}</span>
      </h4>
      <RunBadges run={run} />
      <NotCounted run={run} />
      <Rates run={run} targets={targets} />
      <p className="break-words text-sm text-gray-600">
        {run.sessions_planned} sessions. Model {run.real_model ? versions.model : 'none (a script)'}, prompt {prompt(run)}, app {versions.app},
        questions version {versions.questions}, judging version {versions.judge}.
        {' '}Cost {money(run.cost_usd)}{run.cost_estimated ? ' (estimated)' : ''}, {seconds(run.working_seconds)} of work.
        {run.started_by.kind === 'workflow'
          ? <> <a className={linkButton} href={run.started_by.url} target="_blank" rel="noopener noreferrer">Workflow on GitHub</a></>
          : ' Started on a local copy.'}
      </p>
    </li>
  );
}

export default function ExperimentPage({ id }: { id: string }) {
  const { data, error, stalled, reload } = useLoad(
    `experiment/${id}`, () => fetchExperiment(id), (found) => !!found?.runs.some((run) => run.state === 'running'), PACE,
  );
  const running = data?.runs.find((run) => run.state === 'running');
  return (
    <>
      <Back href={experimentsHref}>All experiments</Back>
      {error && <ErrorNote error={error} doing="find" onRetry={reload} />}
      {!data && !error && <Loading what="the experiment" />}
      {data && (
        <>
          <div>
            <h3 className="text-xl font-semibold text-gray-900">{data.experiment.title}</h3>
            <p className="mt-1 max-w-prose text-gray-800">{data.experiment.question}</p>
            <p className="mt-2 max-w-prose text-sm text-gray-700">{data.experiment.about}</p>
            <p className="mt-1 max-w-prose text-sm text-gray-700"><strong>What it can’t show:</strong> {data.experiment.limits}</p>
          </div>
          <About status={data} />
          {running && <RunningNotice run={running} href={experimentRunHref(running.id)} stalled={stalled} onReload={reload} />}

          <Panel heading="h3" id="measures" title="What is measured">
            <dl className="space-y-2 text-sm">
              {data.experiment.measures.map((m) => (
                <div key={m.id}>
                  <dt className="font-semibold text-gray-900">{m.title}</dt>
                  <dd className="text-gray-700">{m.success}. Judged by {m.judged_by === 'code' ? 'code' : 'a model'}.</dd>
                  {m.targets && <dd className="text-gray-700">{valuesText(m.targets)}.</dd>}
                </div>
              ))}
            </dl>
          </Panel>

          <ExperimentChart experiment={data.experiment} runs={data.runs} />

          <Panel heading="h3" id="runs" title="Runs">
            {data.runs.length === 0
              ? <Notice tone="plain">It hasn’t run yet, so there are no numbers.</Notice>
              : <ol aria-label="Runs, newest first" className="space-y-3">{data.runs.map((run) => <Run key={run.id} run={run} targets={targetsOf(data.experiment.measures)} />)}</ol>}
          </Panel>
        </>
      )}
    </>
  );
}
