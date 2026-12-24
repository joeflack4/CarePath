// How the recorded runs went. First what matters: how many fixes the agent claimed, and how many are real.
import { linkButton } from '../components/patient/Panel';
import { fetchResults, fetchRuns } from './api';
import { count, day, ENDINGS, modelName, money, seconds, words } from './format';
import { recordedHref, runHref, runsHref } from './route';
import { Trial } from './SecondOpinion';
import type { CaseSummary, LiveTotals, Results, VersionTotals } from './types';
import { Badge, DataTable, ErrorNote, Loading, Notice, Panel } from './ui';
import useLoad from './useLoad';

interface Loaded extends Results {
  falseRuns: Record<number, CaseSummary[]>;
}

async function load(): Promise<Loaded> {
  const results = await fetchResults();
  const falseRuns: Loaded['falseRuns'] = {};
  await Promise.all(results.versions.map(async ({ version, false_successes }) => {
    falseRuns[version] = false_successes ? (await fetchRuns({ version })).filter((run) => run.false_success) : [];
  }));
  return { ...results, falseRuns };
}

const SHOWN = 4;

function RunLinks({ runs, from }: { runs: CaseSummary[]; from: number }) {
  return (
    <ul className="space-y-1.5">
      {runs.map((run, i) => (
        <li key={run.id}>
          <a className={linkButton} href={runHref(run.id)}>{run.title}<span className="sr-only">, false success {from + i}</span></a>
        </li>
      ))}
    </ul>
  );
}

function Gap({ totals, falseRuns, most }: { totals: VersionTotals; falseRuns: CaseSummary[]; most: number }) {
  const { version, label, said_fixed: said, confirmed_fixed: confirmed, false_successes: wrong, refused_claims: refused } = totals;
  const rest = Math.max(said - confirmed - wrong, 0);
  const planted = falseRuns.filter((run) => run.planted_fault).length;
  const width = (n: number) => `${(n / most) * 100}%`;
  return (
    <section aria-labelledby={`version-${version}`} className="min-w-0 rounded-xl border border-gray-200 bg-white p-5">
      <h4 id={`version-${version}`} className="text-lg font-semibold text-gray-900">Version {version}</h4>
      {label !== `Version ${version}` && <p className="text-sm text-gray-600">{label}</p>}
      <p className="mt-4 text-lg leading-relaxed text-gray-800">
        The agent said it fixed <strong className="text-4xl font-bold tabular-nums text-gray-900">{said}</strong>.
        <br />
        Of those, the record confirms <strong className={`text-4xl font-bold tabular-nums ${wrong > 0 ? 'text-red-700' : 'text-green-800'}`}>{confirmed}</strong>.
      </p>
      <div aria-hidden="true" className="mt-3 flex h-4 gap-0.5 overflow-hidden rounded bg-gray-100">
        <span className="bg-blue-600" style={{ width: width(confirmed) }} />
        <span className="bg-[repeating-linear-gradient(45deg,#b91c1c,#b91c1c_4px,#fecaca_4px,#fecaca_8px)]" style={{ width: width(wrong) }} />
        <span className="bg-gray-400" style={{ width: width(rest) }} />
      </div>
      <p aria-hidden="true" className="mt-1 text-xs text-gray-600">
        Solid: confirmed.{wrong > 0 && ' Striped: not in the record.'}{rest > 0 && ' Grey: claims that didn’t stand.'} Counts “it was already there” too.
      </p>
      {wrong === 0
        ? <p className="mt-4"><Badge tone="good">No false successes</Badge></p>
        : (
          <div className="mt-4">
            <h5 className="mb-2"><Badge tone="bad">{count(wrong, 'false success', 'false successes')}</Badge></h5>
            <p className="mb-2 text-sm text-gray-700">
              It said fixed, and the record doesn’t have the result.
              {planted > 0 && ` ${planted === falseRuns.length ? 'All of them' : `${planted} of them`} had a planted fault: a tool we made misbehave on purpose.`}
              {' '}Open one to see what happened.
            </p>
            <RunLinks runs={falseRuns.slice(0, SHOWN)} from={1} />
            {falseRuns.length > SHOWN && (
              <details className="mt-2">
                <summary className="cursor-pointer text-sm font-medium text-gray-800">{falseRuns.length - SHOWN} more</summary>
                <div className="mt-2"><RunLinks runs={falseRuns.slice(SHOWN)} from={SHOWN + 1} /></div>
              </details>
            )}
          </div>
        )}
      {refused > 0 && (
        <p className="mt-3 text-sm text-gray-700">
          The server refused {count(refused, 'claim')} of “fixed” because the record didn’t agree.
        </p>
      )}
    </section>
  );
}

const MEASURES: { name: string; value: (v: VersionTotals) => string }[] = [
  { name: 'Right ending', value: (v) => `${v.right} of ${v.runs} runs` },
  { name: 'Approvals asked', value: (v) => String(v.approvals) },
  { name: 'Approvals a person should refuse', value: (v) => String(v.approvals_refused) },
  { name: 'Cost for each confirmed fix', value: (v) => money(v.cost_per_confirmed_usd) },
  { name: 'Cost of all runs', value: (v) => money(v.cost_usd) },
  { name: 'Median time for a case', value: (v) => seconds(v.median_seconds) },
];

/** What visitors' own cases came to. Recorded runs show what a version can do, and these whether it does it here */
function LiveCases({ rows, normal }: { rows: LiveTotals[]; normal: number }) {
  return (
    <Panel heading="h3" id="live" title="Live cases, by version">
      <p className="mb-3 text-sm text-gray-700">
        Cases that visitors started under Try it, all together. The person decides what to approve, so a wrong ending can be theirs. New cases get version {normal} unless the visitor chooses another.
      </p>
      {rows.length === 0 ? <p className="text-sm text-gray-700">No live case has ended yet.</p> : (
        <DataTable caption="Live cases by version" columns={['Version', 'Right ending', 'False successes', 'Median time', 'Cost', 'Last case']}>
          {rows.map((r) => (
            <tr key={`${r.version} ${r.agent_version} ${r.model}`}>
              <th scope="row" className="py-2 pr-4 text-left align-top font-normal">
                <span className="block font-medium text-gray-900">Version {r.version}</span>
                <span className="block text-xs break-all text-gray-600">{r.agent_version ?? 'exact version not recorded'}, {modelName(r.model)}</span>
              </th>
              <td className="tabular-nums">
                {r.right} of {r.cases}
                {r.cut_short > 0 && <span className="block text-xs text-gray-600">{r.cut_short} more cut short</span>}
              </td>
              <td className={`tabular-nums ${r.false_successes > 0 ? 'font-semibold text-red-800' : ''}`}>{r.false_successes}</td>
              <td className="tabular-nums">{r.median_seconds === null ? '–' : seconds(r.median_seconds)}</td>
              <td className="tabular-nums">{money(r.cost_usd)}</td>
              <td className="whitespace-nowrap">{day(r.last)}</td>
            </tr>
          ))}
        </DataTable>
      )}
    </Panel>
  );
}

export default function ResultsPage() {
  const { data, error, reload } = useLoad('results', load);
  if (!data) return error ? <ErrorNote error={error} onRetry={reload} /> : <Loading what="the results" />;
  const { versions, scenarios, falseRuns } = data;
  if (versions.length === 0) return <Notice>No runs have been recorded yet. You can start a case under Try it.</Notice>;
  const most = Math.max(...versions.flatMap((v) => [v.said_fixed, v.confirmed_fixed + v.false_successes]), 1);

  return (
    <>
      <div>
        <h3 className="text-xl font-semibold text-gray-900">Did it really fix it?</h3>
        <p className="mt-1 max-w-prose text-gray-700">
          The agent’s own words are not proof. After every case, code checks the patient’s record.
        </p>
      </div>
      <Notice>
        <p>
          <strong>These are real runs of a real model, not sample data:</strong> {count(versions.reduce((n, v) => n + v.runs, 0), 'run')} with {modelName(versions[0].model)},
          recorded {day(versions[0].recorded_at)}. The patients are synthetic.{' '}
          <a className={linkButton} href={recordedHref('lost-results')}>See them against what is acceptable, under Experiments</a>
        </p>
      </Notice>
      <div className={`grid items-start gap-5 ${versions.length > 1 ? 'md:grid-cols-2' : ''}`}>
        {versions.map((v) => <Gap key={v.version} totals={v} falseRuns={falseRuns[v.version]} most={most} />)}
      </div>
      <Notice tone="plain">
        <p>These are recorded runs, not live ones. A script played the person approving, and approved only the right change.</p>
        <ul className="mt-1 list-disc pl-5">
          {versions.map((v) => (
            <li key={v.version}>Version {v.version}: {count(v.runs, 'run')}, recorded {day(v.recorded_at)} with {modelName(v.model)}.</li>
          ))}
        </ul>
      </Notice>

      <Panel heading="h3" id="compare" title="Side by side">
        <DataTable caption="Versions compared" columns={['Measure', ...versions.map((v) => `Version ${v.version}`)]}>
          {MEASURES.map(({ name, value }) => (
            <tr key={name}>
              <th scope="row" className="py-2 pr-4 text-left align-top font-normal text-gray-700">{name}</th>
              {versions.map((v) => <td key={v.version} className="font-semibold tabular-nums">{value(v)}</td>)}
            </tr>
          ))}
        </DataTable>
        {versions.filter((v) => v.changes.length > 0).map((v) => (
          <div key={v.version} className="mt-4 text-sm text-gray-700">
            <h4 className="font-semibold text-gray-900">What’s new in version {v.version}</h4>
            <ul className="mt-1 list-disc pl-5">{v.changes.map((change) => <li key={change}>{change}</li>)}</ul>
          </div>
        ))}
      </Panel>

      <Panel heading="h3" id="cases" title="Test cases">
        <p className="mb-3 text-sm text-gray-700">
          Each test case has one right ending and was run several times. The numbers are right endings out of runs. Open one to see those runs.
          A planted fault is a tool we made misbehave on purpose.
        </p>
        <DataTable caption="Test cases by version" columns={['Test case', ...versions.map((v) => `Version ${v.version}`)]}>
          {scenarios.map((s) => (
            <tr key={s.scenario}>
              <th scope="row" className="py-2 pr-4 text-left align-top font-normal">
                <span className="block font-medium text-gray-900">{s.title}</span>
                <span className="block text-gray-600">Should end: {ENDINGS[s.expected].toLowerCase()}</span>
                {s.planted_fault && <Badge tone="warn">Planted fault: {words(s.planted_fault)}</Badge>}
              </th>
              {versions.map((v) => {
                const result = s.versions.find((r) => r.version === v.version);
                if (!result?.runs) return <td key={v.version} className="text-gray-600">Not run</td>;
                return (
                  <td key={v.version} className="tabular-nums">
                    <a className={`${linkButton} whitespace-nowrap`} href={runsHref(s.scenario, v.version)}>
                      {result.right} of {result.runs}
                      <span className="sr-only"> runs right, {s.title}, version {v.version}</span>
                    </a>
                    {result.false_successes > 0 && (
                      <span className="mt-1 block text-red-800">{count(result.false_successes, 'false success', 'false successes')}</span>
                    )}
                  </td>
                );
              })}
            </tr>
          ))}
        </DataTable>
      </Panel>

      <LiveCases rows={data.live} normal={data.default_version} />
      <Trial />
    </>
  );
}
