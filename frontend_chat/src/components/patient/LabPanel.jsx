// A patient's lab tests, and the trend of the chosen one.
import { useState } from 'react';
import { flagMark, formatTime, resultValue } from '../../services/format';
import DataTable from './DataTable';
import LabTrend from './LabTrend';
import Panel, { plainButton } from './Panel';

/** Start on something worth seeing: a corrected result, else one outside its range. */
function firstChoice(tests) {
  const latest = (test) => test.results.at(-1);
  return (tests.find((t) => latest(t).corrected) || tests.find((t) => latest(t).abnormal) || tests[0])?.loinc;
}

function Flag({ result }) {
  if (!result.flag_text) return <span className="text-gray-600">No range</span>;
  return result.abnormal
    ? <span className="font-medium whitespace-nowrap text-red-700"><span aria-hidden="true">{flagMark(result)}</span> {result.flag_text}</span>
    : <span className="text-gray-600">{result.flag_text}</span>;
}

export default function LabPanel({ tests, fresh, onAsk }) {
  const [chosen, setChosen] = useState(() => firstChoice(tests));
  const test = tests.find((t) => t.loinc === chosen) || tests[0];

  if (!test) {
    return <Panel id="labs" title="Lab results"><p className="text-sm text-gray-700">There are no lab results yet.</p></Panel>;
  }
  const isFresh = (result) => fresh.has(`${result.id}:${result.version}`);

  return (
    <Panel id="labs" title="Lab results">
      <div className="grid gap-6 md:grid-cols-[minmax(0,15rem)_minmax(0,1fr)]">
        <ul className="max-h-64 space-y-1 overflow-y-auto p-1 md:max-h-none">
          {tests.map((t) => {
            const latest = t.results.at(-1);
            return (
              <li key={t.loinc}>
                <button
                  type="button"
                  aria-pressed={t.loinc === test.loinc}
                  onClick={() => setChosen(t.loinc)}
                  className={`flex w-full items-baseline justify-between gap-3 rounded-lg px-3 py-2 text-left text-sm focus-visible:outline-3 focus-visible:outline-blue-300 ${t.loinc === test.loinc ? 'bg-blue-50 text-blue-900' : 'hover:bg-gray-50'}`}
                >
                  <span className="font-medium">
                    {t.name}
                    {t.results.some(isFresh) && <span className="ml-2 rounded bg-blue-600 px-1.5 py-0.5 text-xs font-medium text-white">New</span>}
                  </span>
                  <span className={`shrink-0 tabular-nums ${latest.abnormal ? 'font-medium text-red-700' : 'text-gray-700'}`}>
                    {latest.abnormal && <><span aria-hidden="true">{flagMark(latest)} </span><span className="sr-only">{latest.flag_text} </span></>}
                    {latest.value ?? 'Text'}
                  </span>
                </button>
              </li>
            );
          })}
        </ul>

        <div className="min-w-0">
          <div className="mb-3 flex flex-wrap items-center justify-between gap-3">
            <h3 className="font-semibold text-gray-900">{test.name}</h3>
            <button type="button" className={plainButton} onClick={() => onAsk(`What does the latest ${test.name} result mean?`)}>
              Ask about this
            </button>
          </div>
          <LabTrend key={test.loinc} test={test} />
          <div className="mt-3">
            <DataTable caption={`${test.name} results`} columns={['Taken', 'Result', 'Range', 'Flag', 'Status']}>
              {[...test.results].reverse().map((r) => (
                <tr key={r.id} className={isFresh(r) ? 'bg-blue-50' : ''}>
                  <td className="whitespace-nowrap">{formatTime(r.at)}</td>
                  <td className={r.value === null ? 'min-w-40' : 'whitespace-nowrap'}>{resultValue(r)}</td>
                  <td className="whitespace-nowrap">{r.low === null ? 'None' : `${r.low} to ${r.high}`}</td>
                  <td><Flag result={r} /></td>
                  <td>{r.corrected ? `Corrected${r.previous.length ? `, was ${r.previous.at(-1)}` : ''}` : 'Final'}</td>
                </tr>
              ))}
            </DataTable>
          </div>
        </div>
      </div>
    </Panel>
  );
}
