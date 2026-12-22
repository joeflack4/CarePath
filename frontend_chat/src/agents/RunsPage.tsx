// The recorded runs of one test case on one version.
import { linkButton } from '../components/patient/Panel';
import { fetchRuns } from './api';
import { modelName, money, seconds, time, verdict, words } from './format';
import { resultsHref, runHref } from './route';
import { Back, Badge, ErrorNote, Loading, Notice } from './ui';
import useLoad from './useLoad';

export default function RunsPage({ scenario, version }: { scenario: string; version: number }) {
  const { data, error, reload } = useLoad(`runs/${scenario}/${version}`, () => fetchRuns({ scenario, version }));
  return (
    <>
      <Back href={resultsHref}>All results</Back>
      {!data && (error ? <ErrorNote error={error} onRetry={reload} /> : <Loading what="the runs" />)}
      {data && data.length === 0 && <Notice>There are no recorded runs of this test case on version {version}.</Notice>}
      {data && data.length > 0 && (
        <>
          <div>
            <h3 className="text-xl font-semibold text-gray-900">{data[0].title}</h3>
            <p className="mt-1 text-gray-700">
              {data.length} recorded {data.length === 1 ? 'run' : 'runs'} on version {version}, with {modelName(data[0].model)}.
              The same model doesn’t always do the same thing.
            </p>
            {data[0].planted_fault && <p className="mt-2"><Badge tone="warn">Planted fault: {words(data[0].planted_fault)}</Badge></p>}
          </div>
          <ol className="space-y-3">
            {data.map((run, i) => {
              const { tone, text } = verdict(run);
              return (
                <li key={run.id} className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2 rounded-xl border border-gray-200 bg-white p-4">
                  <div className="min-w-0">
                    <a className={linkButton} href={runHref(run.id)}>Run {i + 1}<span className="sr-only">: {text}</span></a>
                    <p className="text-sm text-gray-600">{time(run.started_at)}. Took {seconds(run.seconds)}, cost {money(run.cost_usd)}.</p>
                  </div>
                  <Badge tone={tone}>{text}</Badge>
                </li>
              );
            })}
          </ol>
        </>
      )}
    </>
  );
}
