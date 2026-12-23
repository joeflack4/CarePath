// All experiments: what each one asks, when it last ran and what its latest rates are.
import { linkButton } from '../components/patient/Panel';
import { fetchExperiments, fetchRecorded } from './api';
import { About, Rates, RunBadges, RunningNotice } from './experimentBits';
import { PACE } from './experimentFormat';
import { count, day, time } from './format';
import { experimentHref, experimentRunHref, recordedHref } from './route';
import { targetsOf } from './targets';
import type { Experiment } from './types';
import { ErrorNote, Loading, Notice } from './ui';
import useLoad from './useLoad';

function Card({ experiment }: { experiment: Experiment }) {
  const { id, title, question, parts, runs, last_run: last } = experiment;
  return (
    <section aria-labelledby={`experiment-${id}`} className="min-w-0 rounded-xl border border-gray-200 bg-white p-5">
      <h4 id={`experiment-${id}`} className="text-lg font-semibold text-gray-900">
        <a className="rounded underline-offset-2 hover:underline focus-visible:outline-3 focus-visible:outline-offset-2 focus-visible:outline-blue-300" href={experimentHref(id)}>
          {title}
        </a>
      </h4>
      <p className="mt-1 text-gray-700">{question}</p>
      <p className="mt-2 text-sm text-gray-600">
        {last ? <>Last run {time(last.started_at)}. {count(runs, 'run')} in all.</> : 'It hasn’t run yet.'}
      </p>
      {last && <div className="mt-2"><RunBadges run={last} /></div>}
      {[...parts].sort((a, b) => Number(a.purpose === 'improve') - Number(b.purpose === 'improve')).map((part) => (
        <div key={part.id} className="mt-3 border-t border-gray-100 pt-3">
          {parts.length > 1 && <h5 className="mb-1 text-sm font-semibold text-gray-900">{part.title}</h5>}
          {part.latest
            ? (
              <>
                <p className="mb-2 text-sm text-gray-600">
                  Latest rates, from <a className={linkButton} href={experimentRunHref(part.latest.id)}>the run of {day(part.latest.started_at)}</a>
                  {part.latest.real_model ? ` with ${part.latest.versions.model}` : ', a mock run'}:
                </p>
                <Rates run={part.latest} targets={targetsOf(experiment.measures)} />
              </>
            )
            : <p className="text-sm text-gray-700">No run counts yet, so there are no rates.</p>}
        </div>
      ))}
      <p className="mt-3"><a className={linkButton} href={experimentHref(id)}>All runs<span className="sr-only"> of {title}</span></a></p>
    </section>
  );
}

// Loaded apart, so that a problem with one doesn't hide the other
function Recorded() {
  const { data, error, reload } = useLoad('recorded', fetchRecorded);
  return (
    <section aria-labelledby="recorded-title" className="space-y-3">
      <div>
        <h3 id="recorded-title" className="text-xl font-semibold text-gray-900">Recorded tests</h3>
        <p className="mt-1 max-w-prose text-gray-700">
          Tests of the agents, the chat and the app that were run by hand, with the numbers they gave then. They aren’t runs of the
          experiments above, so they are in no chart over time.
        </p>
      </div>
      {error && <ErrorNote error={error} onRetry={reload} />}
      {!data && !error && <Loading what="the recorded tests" />}
      {data && (
        <ul aria-label="Recorded tests" className="space-y-3">
          {data.items.map((test) => (
            <li key={test.id} className="rounded-xl border border-gray-200 bg-white p-4">
              <p><a className={linkButton} href={recordedHref(test.id)}>{test.title}</a></p>
              <p className="mt-1 text-sm text-gray-700">{test.question}</p>
              <p className="mt-1 text-sm text-gray-600">Recorded {day(test.run_at)}</p>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

export default function ExperimentsPage() {
  const { data, error, stalled, reload } = useLoad(
    'experiments', fetchExperiments, (found) => !!found?.items.some((e) => e.last_run?.state === 'running'), PACE,
  );
  return (
    <>
      <div>
        <h3 className="text-xl font-semibold text-gray-900">Experiments</h3>
        <p className="mt-1 max-w-prose text-gray-700">
          Each one asks the chat a fixed set of questions, judges every answer, and keeps the numbers and the conversations.
        </p>
      </div>
      {error && <ErrorNote error={error} onRetry={reload} />}
      {!data && !error && <Loading what="the experiments" />}
      {data && (
        <>
          <About status={data} />
          {data.items.map((e) => e.last_run?.state === 'running' && (
            <RunningNotice key={e.id} run={e.last_run} href={experimentRunHref(e.last_run.id)} stalled={stalled} onReload={reload} />
          ))}
          {data.items.length === 0 && <Notice>There are no experiments yet.</Notice>}
          {data.items.map((e) => <Card key={e.id} experiment={e} />)}
        </>
      )}
      <Recorded />
    </>
  );
}
