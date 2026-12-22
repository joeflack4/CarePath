// The growth chart, a SMART app. The server connects it for someone who is signed in and may see the patient.
import { useEffect, useState } from 'react';
import { featureUrl, request, SAME_ADDRESS } from '../../services/api';
import { formatDay, formatPercentile, formatUnit } from '../../services/format';
import { OUTSIDE } from '../../services/navigate';
import DataTable from './DataTable';
import GrowthChart from './GrowthChart';
import Panel, { plainButton, primaryButton } from './Panel';

// Fixed text for each code the server can send back
const PROBLEMS = {
  access_denied: ['Access was not allowed', 'You said no, so the growth chart has not read anything.'],
  missing_scope: ['Not enough access', 'The growth chart needs both the patient details and the measurements. At least one was not allowed.'],
  session_expired: ['The growth chart session expired', 'Access has ended. Open the record again to keep looking.'],
  state_mismatch: ['That sign-in could not be matched', 'The answer did not belong to a sign-in started in this browser, so it was ignored.'],
  sign_in_failed: ['The sign-in did not finish', 'The record server refused the request.'],
  no_patient: ['No patient was chosen', 'The record server did not say which patient to show.'],
  incomplete_patient: ['This record cannot be charted', 'Growth curves need a birth date, and a sex of male or female.'],
  server_not_allowed: ['That record server is not allowed', 'This demo only opens its own records and the SMART sandbox.'],
  server_unreachable: ['The record server did not answer', 'Check the internet connection, then try again.'],
  server_problem: ['The record server had a problem', 'Its answer could not be used. Try again in a moment.'],
  not_configured: ['The growth chart is not set up here', 'This copy of the app does not know its own address (APP_URL).'],
};

// Problems that may pass by themselves. After any other, the server waits until the visitor allows access.
const TRY_AGAIN = new Set(['server_unreachable', 'server_problem']);

/** @param {string} [result] - What came back from the access page, if the visitor was there */
export default function GrowthPanel({ mrn, firstName, adult, result, onAsk, large = false, heading = 'h2' }) {
  const [chart, setChart] = useState(null);
  const [round, setRound] = useState(0);

  useEffect(() => {
    let active = true;
    let expiry;
    request(featureUrl('/growth-chart/data', { patient: mrn }))
      .catch(({ status }) => ({ open: false, error: status ? 'server_problem' : 'server_unreachable' }))
      .then((data) => {
        if (!active) return;
        setChart(data);
        // Ask again just after access ends. The server connects again, unless the visitor chose when it should end
        if (data.open) expiry = setTimeout(() => setRound((n) => n + 1), data.expires_in * 1000 + 600);
      });
    return () => {
      active = false;
      clearTimeout(expiry);
    };
  }, [mrn, round]);

  // On a phone the chart is below the fold, so come back to it after the access page
  const loaded = chart !== null;
  useEffect(() => {
    if (loaded && result && window.innerWidth < 1024) document.getElementById('growth').scrollIntoView();
  }, [loaded, result]);

  const panel = { id: 'growth', title: 'Growth chart', heading };
  if (!chart) return <Panel {...panel}><p className="py-24 text-center text-sm text-gray-600">Loading…</p></Panel>;

  const problem = PROBLEMS[chart.error || (result !== 'connected' && result)];
  const notice = problem && (
    <div role="alert" className="mb-5 rounded-lg border border-amber-300 bg-amber-50 px-4 py-3 text-sm text-amber-950">
      <strong className="block">{problem[0]}</strong>
      {problem[1]}
      {chart.open && mrn !== OUTSIDE && ' The chart is still here because you are signed in.'}
    </div>
  );
  if (chart.open) {
    return (
      <Panel {...panel}>
        {notice}
        <OpenChart chart={chart} outside={mrn === OUTSIDE} onAsk={onAsk} large={large} />
      </Panel>
    );
  }
  return (
    <Panel {...panel}>
      {notice}
      <div className="rounded-lg bg-gray-50 px-5 py-8 sm:px-8">
        <p className="max-w-prose text-gray-800">
          {mrn === OUTSIDE
            ? 'Open a record from the public SMART sandbox to see it on the growth curves.'
            : adult
              ? `The CDC growth curves cover ages 2 to 20, so ${firstName}'s measurements will show as a table only.`
              : `See ${firstName}'s height, weight and BMI on the CDC growth curves.`}
        </p>
        <div className="mt-5">
          {mrn === OUTSIDE
            ? <a className={primaryButton} href={featureUrl('/growth-chart/launch')}>Open an outside record</a>
            : SAME_ADDRESS && !TRY_AGAIN.has(chart.error)
              ? <a className={primaryButton} href={featureUrl('/fhir/auth/open', { patient: mrn })}>Open growth chart</a>
              : <button type="button" className={primaryButton} onClick={() => setRound((n) => n + 1)}>Try again</button>}
        </div>
      </div>
    </Panel>
  );
}

function OpenChart({ chart, outside, onAsk, large }) {
  // Start on the first measure that has readings
  const [chosen, setChosen] = useState(() => (chart.measures.find((m) => m.readings.length) || chart.measures[0]).id);
  const measure = chart.measures.find((m) => m.id === chosen);
  const plotted = measure.readings.filter((r) => r.percentile !== null);
  const skipped = chart.skipped.reduce((sum, s) => sum + s.count, 0);
  const given = chart.patient.name.split(' ')[0];
  const source = `Read over FHIR from ${chart.server}.`;
  const skippedList = skipped > 0 && (
    <details className="mt-3">
      <summary className="cursor-pointer text-sm font-medium text-blue-700">
        {skipped} of {chart.read} records skipped
      </summary>
      <ul className="mt-2 list-disc pl-5 text-sm text-gray-800">
        {chart.skipped.map((s) => <li key={s.reason}>{s.count} {s.reason}</li>)}
      </ul>
    </details>
  );

  // Nothing to draw, ever: the person is older or younger than the curves, and so was every measurement
  const { age } = chart.patient;
  if ((age >= 20 || age < 2) && chart.measures.every((m) => m.readings.every((r) => r.percentile === null))) {
    const recorded = chart.measures.filter((m) => m.readings.length);
    return (
      <>
        {outside && <Outside patient={chart.patient} />}
        <div className="rounded-lg bg-gray-50 px-5 py-8 text-gray-800 sm:px-8">
          <p className="font-semibold text-gray-900">Growth curves are for ages 2 to 20</p>
          <p className="mt-1 max-w-prose">
            {given} is {age < 2 ? 'under 2' : age}, so there&apos;s no growth chart to show.
            {recorded.length > 0 && ` ${given}’s measurements are below.`}
          </p>
        </div>
        {recorded.map((m) => <Readings key={m.id} measure={m} />)}
        {skippedList}
        <p className="mt-4 text-xs text-gray-600">{source}</p>
      </>
    );
  }

  function onKeyDown(event) {
    const step = { ArrowRight: 1, ArrowLeft: -1 }[event.key];
    if (!step) return;
    const at = chart.measures.findIndex((m) => m.id === chosen);
    const next = chart.measures[(at + step + chart.measures.length) % chart.measures.length].id;
    setChosen(next);
    document.getElementById(`measure-${next}`).focus();
  }

  return (
    <>
      {outside && <Outside patient={chart.patient} />}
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
        {!outside && (
          <button type="button" className={plainButton} onClick={() => onAsk(`How does ${given}'s ${chosen === 'bmi' ? 'BMI' : chosen} compare with other children of the same age?`)}>
            Ask about this
          </button>
        )}
      </div>

      <div id="growth-measure" role="tabpanel" aria-labelledby={`measure-${chosen}`}>
        {plotted.length ? <GrowthChart measure={measure} ages={chart.ages} large={large} /> : (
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

        <Readings measure={measure} percentiles />
        {skippedList}
      </div>
      <p className="mt-4 text-xs text-gray-600">{source} Curves: CDC 2000 growth charts, 3rd to 97th percentile.</p>
    </>
  );
}

/** Who an outside record is about. The app's own pages already say */
function Outside({ patient }) {
  return (
    <p className="mb-4 text-gray-800">
      <strong>{patient.name}</strong>, {patient.age} years old, {patient.sex}. Born {formatDay(patient.birth_date)}.
    </p>
  );
}

function Readings({ measure, percentiles = false }) {
  const columns = ['Date', 'Age', `${measure.name} (${formatUnit(measure.unit)})`, ...(percentiles ? ['Percentile'] : [])];
  return (
    <details className="mt-4 border-t border-gray-200 pt-4">
      <summary className="cursor-pointer text-sm font-medium text-blue-700">{measure.name} as a table ({measure.readings.length})</summary>
      <div className="mt-3">
        <DataTable caption={`${measure.name} measurements`} columns={columns}>
          {[...measure.readings].reverse().map((r) => (
            <tr key={r.id}>
              <td className="whitespace-nowrap">{formatDay(r.date)}</td>
              <td>{r.age.toFixed(1)}</td>
              <td>{r.value}{r.converted_from && <span className="text-gray-600"> (converted)</span>}</td>
              {percentiles && <td>{formatPercentile(r.percentile) || 'Outside ages 2 to 20'}</td>}
            </tr>
          ))}
        </DataTable>
      </div>
    </details>
  );
}
