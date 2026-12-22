// What the experiment pages share: how a rate, a run's state and where the numbers come from are written.
import { linkButton } from '../components/patient/Panel';
import { count, day, modelName, time } from './format';
import Against from './Against';
import { percent, progress } from './experimentFormat';
import type { TargetsById } from './targets';
import type { ExperimentRun, ExperimentStatus, Measure } from './types';
import { Badge, Notice } from './ui';

/** A rate always comes with its counts and its range */
export function Rate({ measure }: { measure: Measure }) {
  const counted = measure.successes + measure.failures;
  return (
    <span className="tabular-nums">
      {measure.rate === null || measure.low === null || measure.high === null
        ? 'Nothing to count'
        : (
          <>
            <strong className="font-semibold text-gray-900">{measure.successes} of {counted}</strong>
            {' '}({percent(measure.rate)}, likely {percent(measure.low)} to {percent(measure.high)})
          </>
        )}
      {measure.not_judged > 0 && <span className="text-gray-600">, {measure.not_judged} not judged</span>}
    </span>
  );
}

export function Rates({ run, targets }: { run: ExperimentRun; targets: TargetsById }) {
  return (
    <dl className="grid gap-x-4 gap-y-1 text-sm sm:grid-cols-[max-content_1fr]">
      {run.measures.map((measure) => (
        <div key={measure.id} className="contents">
          <dt className="text-gray-700">{measure.title}</dt>
          <dd className="mb-2 text-gray-800">
            <Rate measure={measure} />
            <Against run={run} measure={measure} targets={targets[measure.id]} />
          </dd>
        </div>
      ))}
    </dl>
  );
}

/** Everything that keeps a run from being taken at face value, in words */
export function RunBadges({ run }: { run: ExperimentRun }) {
  return (
    <span className="flex flex-wrap gap-2">
      {run.state === 'running' && <Badge tone="info">Going on: {progress(run)}</Badge>}
      {run.state === 'incomplete' && <Badge tone="warn">Incomplete: {progress(run)}</Badge>}
      {run.state === 'finished' && !run.counted && <Badge tone="bad">Not counted</Badge>}
      {!run.real_model && <Badge tone="warn">Mock run</Badge>}
      {run.purpose === 'improve' && <Badge>Used while improving the chat</Badge>}
      {run.sessions_failed > 0 && <Badge tone="warn">{count(run.sessions_failed, 'question')} without an answer</Badge>}
    </span>
  );
}

export function NotCounted({ run }: { run: ExperimentRun }) {
  if (run.counted || run.state !== 'finished') return null;
  return <p className="text-sm text-red-800">This run doesn’t count: {run.why_not_counted?.replace(/\.$/, '')}.</p>;
}

/** Says plainly what kind of numbers a run has */
export function Provenance({ run }: { run: ExperimentRun }) {
  return (
    <Notice tone={run.real_model ? 'plain' : 'warn'}>
      {run.real_model
        ? <>Real answers from {run.versions.model}, asked on {day(run.started_at)}{run.live ? ' on the live site' : ' on a local copy'}.</>
        : <><strong>Mock run:</strong> {modelName('scripted')} wrote these answers on {day(run.started_at)}. They say nothing about a real model.</>}
      {' '}All questions and patients are synthetic.
    </Notice>
  );
}

/** How runs are started, and what is true of this copy of the app */
export function About({ status }: { status: ExperimentStatus }) {
  return (
    <>
      <Notice tone="plain">
        <p>
          {status.real_model
            ? `The numbers come from real runs: the chat’s own code asks ${status.model} and every answer is kept.`
            : 'This copy is in mock mode: a script answers instead of a model, so its numbers say nothing about a real one.'}
          {' '}All questions and patients are synthetic.
        </p>
        <p className="mt-1">
          There is no button to start a run. Each one costs money and anyone can sign in here as the admin, so only the owner can start
          one, with a workflow on GitHub.{' '}
          <a className={linkButton} href="https://github.com/joeflack4/CarePath/blob/main/docs/design-experiments.md#who-may-start-a-run" target="_blank" rel="noopener noreferrer">
            How runs are started
          </a>
        </p>
        {!status.can_run && status.why_not && <p className="mt-1">No run can start on this copy: {status.why_not.replace(/\.$/, '')}.</p>}
      </Notice>
      {!status.survives_restart && <Notice tone="warn">Results here are only in memory, and are lost when the app restarts.</Notice>}
    </>
  );
}

export function RunningNotice({ run, href, stalled, onReload }: { run: ExperimentRun; href?: string; stalled?: boolean; onReload?: () => void }) {
  return (
    <Notice role="status">
      A run is going on, started {time(run.started_at)}: {progress(run)}.
      {href && <> <a className={linkButton} href={href}>Watch this run</a></>}
      {stalled && onReload && <> This page stopped checking. <button type="button" className={linkButton} onClick={onReload}>Check again</button></>}
    </Notice>
  );
}
