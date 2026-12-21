// The growth chart, a SMART app. It shows nothing until the visitor lets it read the record.
import { useEffect, useState } from 'react';
import { featureUrl, SAME_ADDRESS } from '../../services/api';
import { formatDay, formatPercentile, formatUnit } from '../../services/format';
import { goTo } from '../../services/navigate';
import DataTable from './DataTable';
import GrowthChart from './GrowthChart';
import Panel, { linkButton, plainButton, primaryButton } from './Panel';

export const OUTSIDE = 'outside';

// Fixed text for each code the server can send back
const PROBLEMS = {
  access_denied: ['Access was not allowed', 'You said no, so the growth chart has not read anything.'],
  missing_scope: ['Not enough access', 'The growth chart needs both the patient details and the measurements. At least one was not allowed.'],
  session_expired: ['The growth chart session expired', 'Access has ended. Open the chart again to keep looking.'],
  state_mismatch: ['That sign-in could not be matched', 'The answer did not belong to a sign-in started in this browser, so it was ignored. Open the chart again.'],
  sign_in_failed: ['The sign-in did not finish', 'The record server refused the request. Open the chart again.'],
  no_patient: ['No patient was chosen', 'The record server did not say which patient to show.'],
  incomplete_patient: ['This record cannot be charted', 'Growth curves need a birth date, and a sex of male or female.'],
  server_not_allowed: ['That record server is not allowed', 'This demo only opens its own records and the SMART sandbox.'],
  server_unreachable: ['The record server did not answer', 'Check the internet connection, then try again.'],
  server_problem: ['The record server had a problem', 'Its answer could not be used. Try again in a moment.'],
  not_configured: ['The growth chart is not set up here', 'This copy of CarePath does not know its own address (APP_URL).'],
};

export default function GrowthPanel({ mrn, firstName, adult, result, onAsk }) {
  const [chart, setChart] = useState(null);
  const [round, setRound] = useState(0);

  useEffect(() => {
    if (!SAME_ADDRESS) return undefined;
    let active = true;
    let expiry;
    fetch(featureUrl(`/growth-chart/data?patient=${encodeURIComponent(mrn)}`))
      .then((response) => response.json())
      .catch(() => ({ open: false, error: 'server_unreachable' }))
      .then((data) => {
        if (!active) return;
        setChart(data);
        // Ask again just after access ends, to show that it has
        if (data.open) expiry = setTimeout(() => setRound((n) => n + 1), data.expires_in * 1000 + 600);
      });
    return () => {
      active = false;
      clearTimeout(expiry);
    };
  }, [mrn, round]);

  // On a phone the chart is below the fold, so come back to it after the sign-in
  const loaded = chart !== null;
  useEffect(() => {
    if (loaded && result && window.innerWidth < 1024) document.getElementById('growth').scrollIntoView();
  }, [loaded, result]);

  async function signOut() {
    await fetch(featureUrl('/growth-chart/sign-out'), { method: 'POST' });
    goTo(mrn === OUTSIDE ? 'patient' : `patient/${mrn}`);
    setRound((n) => n + 1);
  }

  if (!SAME_ADDRESS) {
    return (
      <Panel id="growth" title="Growth chart">
        <p className="text-sm text-gray-700">
          The growth chart keeps its sign-in in a cookie, so it needs the page and the API at one address. Here they are at
          different ones. The latest measurements are shown above.
        </p>
      </Panel>
    );
  }
  if (!chart) return <Panel id="growth" title="Growth chart"><p className="py-24 text-center text-sm text-gray-600">Loading…</p></Panel>;
  if (chart.open) return <OpenChart chart={chart} mrn={mrn} onAsk={onAsk} onSignOut={signOut} />;

  const problem = PROBLEMS[chart.error || (result !== 'connected' && result)];
  return (
    <Panel id="growth" title="Growth chart">
      {problem && (
        <div role="alert" className="mb-5 rounded-lg border border-amber-300 bg-amber-50 px-4 py-3 text-sm text-amber-950">
          <strong className="block">{problem[0]}</strong>
          {problem[1]}
        </div>
      )}
      <div className="rounded-lg bg-gray-50 px-5 py-8 sm:px-8">
        <p className="max-w-prose text-gray-800">
          {mrn === OUTSIDE
            ? 'Open a record from the public SMART sandbox to see it on the growth curves.'
            : adult
              ? `The CDC growth curves cover ages 2 to 20, so ${firstName}'s measurements will show as a table only.`
              : `See ${firstName}'s height, weight and BMI on the CDC growth curves. The chart is a separate app, so it asks before it reads this record.`}
        </p>
        <div className="mt-5 flex flex-wrap gap-3">
          {mrn !== OUTSIDE && (
            <a className={primaryButton} href={featureUrl(`/fhir/auth/open?patient=${encodeURIComponent(mrn)}`)}>Open growth chart</a>
          )}
          <a className={plainButton} href={featureUrl('/growth-chart/launch')}>Use an outside record</a>
        </div>
        <p className="mt-3 text-sm text-gray-600">Outside records come from the public SMART sandbox (launch.smarthealthit.org), and need internet.</p>
      </div>
    </Panel>
  );
}

function OpenChart({ chart, mrn, onAsk, onSignOut }) {
  const [chosen, setChosen] = useState('height');
  const measure = chart.measures.find((m) => m.id === chosen);
  const plotted = measure.readings.filter((r) => r.percentile !== null);
  const skipped = chart.skipped.reduce((sum, s) => sum + s.count, 0);
  const given = chart.patient.name.split(' ')[0];
  const unit = formatUnit(measure.unit);

  function onKeyDown(event) {
    const step = { ArrowRight: 1, ArrowLeft: -1 }[event.key];
    if (!step) return;
    const at = chart.measures.findIndex((m) => m.id === chosen);
    const next = chart.measures[(at + step + chart.measures.length) % chart.measures.length].id;
    setChosen(next);
    document.getElementById(`measure-${next}`).focus();
  }

  return (
    <Panel
      id="growth"
      title="Growth chart"
      action={<button type="button" className={linkButton} onClick={onSignOut}>Sign out of the chart</button>}
    >
      {mrn === OUTSIDE && (
        <p className="mb-4 text-gray-800">
          <strong>{chart.patient.name}</strong>, {chart.patient.age} years old, {chart.patient.sex}. Born {formatDay(chart.patient.birth_date)}.
        </p>
      )}
      <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
        <div role="tablist" aria-label="Measurement" className="inline-flex rounded-lg bg-gray-100 p-1" onKeyDown={onKeyDown}>
          {chart.measures.map((m) => (
            <button
              key={m.id}
              id={`measure-${m.id}`}
              type="button"
              role="tab"
              aria-selected={m.id === chosen}
              aria-controls="growth-measure"
              tabIndex={m.id === chosen ? 0 : -1}
              onClick={() => setChosen(m.id)}
              className={`rounded-md px-4 py-1.5 text-sm font-medium focus-visible:outline-3 focus-visible:outline-blue-300 ${m.id === chosen ? 'bg-white text-gray-900 shadow-sm' : 'text-gray-700 hover:text-gray-900'}`}
            >
              {m.name}
            </button>
          ))}
        </div>
        {mrn !== OUTSIDE && (
          <button type="button" className={plainButton} onClick={() => onAsk(`How does ${given}'s ${chosen === 'bmi' ? 'BMI' : chosen} compare with other children of the same age?`)}>
            Ask about this
          </button>
        )}
      </div>

      <div id="growth-measure" role="tabpanel" aria-labelledby={`measure-${chosen}`}>
        {plotted.length ? <GrowthChart measure={measure} ages={chart.ages} /> : (
          <p role="status" className="rounded-lg bg-gray-50 px-4 py-10 text-center text-sm text-gray-700">
            {measure.readings.length
              ? `These curves cover ages 2 to 20, and none of ${given}'s measurements were taken then. They are in the table below.`
              : `This record has no ${measure.name} measurements that can be used.`}
          </p>
        )}

        {measure.summary && (
          <div className="mt-5 border-t border-gray-200 pt-4">
            <h3 className="font-semibold text-gray-900">For parents: {measure.summary.label.toLowerCase()}</h3>
            <p className="mt-1 max-w-prose text-gray-800">{measure.summary.text}</p>
            <p className="mt-1 max-w-prose text-sm text-gray-600">
              Synthetic data, not for clinical use. {given}&apos;s care team can explain what growth means for {given}.
            </p>
          </div>
        )}

        <details className="mt-4 border-t border-gray-200 pt-4">
          <summary className="cursor-pointer text-sm font-medium text-blue-700">{measure.name} as a table ({measure.readings.length})</summary>
          <div className="mt-3">
            <DataTable caption={`${measure.name} measurements`} columns={['Date', 'Age', `${measure.name} (${unit})`, 'Percentile']}>
              {[...measure.readings].reverse().map((r) => (
                <tr key={r.id}>
                  <td className="whitespace-nowrap">{formatDay(r.date)}</td>
                  <td>{r.age.toFixed(1)}</td>
                  <td>{r.value}{r.converted_from && <span className="text-gray-600"> (converted)</span>}</td>
                  <td>{formatPercentile(r.percentile) || 'Outside ages 2 to 20'}</td>
                </tr>
              ))}
            </DataTable>
          </div>
        </details>
        {skipped > 0 && (
          <details className="mt-3">
            <summary className="cursor-pointer text-sm font-medium text-blue-700">
              {skipped} of {chart.read} records skipped
            </summary>
            <ul className="mt-2 list-disc pl-5 text-sm text-gray-800">
              {chart.skipped.map((s) => <li key={s.reason}>{s.count} {s.reason}</li>)}
            </ul>
          </details>
        )}
      </div>
      <p className="mt-4 text-xs text-gray-600">Read over FHIR from {chart.server}. Curves: CDC 2000 growth charts, 3rd to 97th percentile.</p>
    </Panel>
  );
}
