// Growth chart: signs in to a health record system with SMART on FHIR, then plots a child's measurements
import { useEffect, useState } from 'react';
import DataTable from './DataTable';
import Plot, { Line } from './Plot';
import { featureUrl } from '../services/api';

const SANDBOX = 'https://launch.smarthealthit.org/v/r4/fhir';

// The API answers with these codes, and adds them to the address when a launch fails
const ERRORS = {
  access_denied: 'Access was denied, so no data was loaded.',
  missing_scope: 'Permission to read measurements was not granted, so there is nothing to plot.',
  session_expired: 'Your session expired. Open a patient to sign in again.',
  state_mismatch: 'The sign-in answer did not match this browser session, so it was not used. Please try again.',
  no_session: 'The sign-in was not found or took too long. Please try again.',
  no_patient: 'No patient was selected.',
  incomplete_patient: 'This patient has no birth date, or no male or female sex, so percentiles cannot be worked out.',
  iss_not_allowed: 'That health record server is not on this demo’s list.',
  discovery_failed: 'The health record server did not answer. Please try again later.',
};
const errorText = (code) => ERRORS[code] || 'Something went wrong while reading the health record. Please try again.';

const launchUrl = (iss, launch) =>
  featureUrl(`/growth-chart/launch?${new URLSearchParams({ iss, ...(launch && { launch }) })}`);

// Signing in uses a cookie, which needs the page and the API to share an address
const canSignIn = new URL(featureUrl('/'), window.location.href).origin === window.location.origin;

function LaunchLink({ iss = 'mock', launch, primary = false, children }) {
  const colors = primary ? 'bg-blue-600 hover:bg-blue-700 text-white' : 'border border-gray-300 hover:bg-gray-50 text-gray-700 bg-white';
  return (
    <a href={launchUrl(iss, launch)} className={`${colors} px-4 py-2 rounded-lg font-medium text-sm transition-colors`}>
      {children}
    </a>
  );
}

function LaunchOptions() {
  if (!canSignIn) {
    return (
      <p className="bg-gray-50 border border-gray-200 p-4 rounded-lg text-sm text-gray-700">
        Signing in needs the page and the API to share one address, so the growth chart isn&apos;t available on this deployment.
      </p>
    );
  }
  return (
    <div className="space-y-6">
      <section>
        <h3 className="font-medium text-gray-900">Open a patient</h3>
        <p className="mt-1 mb-3 text-sm text-gray-600">
          Signs in to a health record system with SMART on FHIR. The demo patients are on a built-in synthetic server.
          The sandbox is a public test server on the internet.
        </p>
        <div className="flex flex-wrap gap-3">
          <LaunchLink launch="demo-girl" primary>Avery (girl, 14)</LaunchLink>
          <LaunchLink launch="demo-boy" primary>Jordan (boy, 9)</LaunchLink>
          <LaunchLink iss={SANDBOX}>SMART sandbox</LaunchLink>
        </div>
      </section>
      <section>
        <h3 className="font-medium text-gray-900">See what happens when</h3>
        <div className="mt-3 flex flex-wrap gap-3">
          <LaunchLink launch="denied">Access is denied</LaunchLink>
          <LaunchLink launch="noscope">A permission is missing</LaunchLink>
          <LaunchLink launch="expired">The session expires after 3 seconds</LaunchLink>
        </div>
      </section>
    </div>
  );
}

function CurvesPlot({ measure, sex }) {
  const { label, unit, points, curves } = measure;
  const plotted = points.filter((point) => point.percentile !== null);
  const values = [...plotted.map((point) => point.value), ...curves.flatMap((curve) => curve.points.map(([, value]) => value))];
  return (
    <Plot
      label={`${label} by age: ${plotted.length} measurements over the CDC percentile curves for ${sex === 'male' ? 'boys' : 'girls'}. The table below has the same values.`}
      xDomain={[2, 20]}
      yDomain={[Math.min(...values) * 0.95, Math.max(...values) * 1.03]}
      xTicks={[2, 4, 6, 8, 10, 12, 14, 16, 18, 20].map((age) => ({ value: age, label: age }))}
      xTitle="Age (years)"
      yTitle={`${label} (${unit})`}
      points={plotted.map((point) => ({
        x: point.age,
        y: point.value,
        title: `${point.value} ${unit}`,
        detail: `${point.date}, percentile ${Math.round(point.percentile)}`,
      }))}
    >
      {({ x, y, right }) => (
        <>
          {curves.map(({ percentile, points: curve }) => (
            <g key={percentile}>
              <Line
                positions={curve.map(([age, value]) => [x(age), y(value)])}
                className={percentile === 50 ? 'stroke-gray-500' : 'stroke-gray-300'}
                strokeWidth={percentile === 50 ? 2 : 1.25}
              />
              <text x={right + 5} y={y(curve.at(-1)[1]) + 4} className="fill-gray-500">{percentile}</text>
            </g>
          ))}
          <Line positions={plotted.map((point) => [x(point.age), y(point.value)])} className="stroke-blue-600" strokeWidth={2} />
          {plotted.map((point, i) => (
            <circle key={i} cx={x(point.age)} cy={y(point.value)} r={4.5} className="fill-blue-600 stroke-white" strokeWidth={1.5} />
          ))}
        </>
      )}
    </Plot>
  );
}

function PatientChart({ data, onSignOut }) {
  const { patient, records_read: recordsRead, skipped, measures } = data;
  const [selected, setSelected] = useState('height');
  const measure = measures[selected];
  const { label, unit, points, summary } = measure;
  const skippedCount = skipped.reduce((sum, { count }) => sum + count, 0);

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h3 className="text-lg font-semibold text-gray-900">{patient.name}</h3>
          <p className="text-sm text-gray-600">
            Born {patient.birth_date}, {patient.sex}. {recordsRead} records read, {skippedCount} skipped.
          </p>
          {skippedCount > 0 && (
            <details className="text-sm text-gray-600">
              <summary className="cursor-pointer">Why records were skipped</summary>
              <ul className="list-disc pl-6">
                {skipped.map(({ reason, count }) => <li key={reason}>{count} × {reason}</li>)}
              </ul>
            </details>
          )}
        </div>
        <button onClick={onSignOut} className="border border-gray-300 hover:bg-gray-50 text-gray-700 px-4 py-2 rounded-lg font-medium text-sm transition-colors">
          Sign out
        </button>
      </div>

      <div role="group" aria-label="Measurement" className="flex gap-2">
        {Object.entries(measures).map(([id, { label: name }]) => (
          <button
            key={id}
            aria-pressed={id === selected}
            onClick={() => setSelected(id)}
            className={`px-4 py-1 rounded-full text-sm font-medium border transition-colors ${
              id === selected ? 'bg-blue-600 border-blue-600 text-white' : 'bg-white border-gray-300 text-gray-700 hover:bg-gray-50'
            }`}
          >
            {name}
          </button>
        ))}
      </div>

      <div className="bg-white p-4 rounded-lg border border-gray-200">
        <CurvesPlot measure={measure} sex={patient.sex} />
        <p className="mt-2 text-xs text-gray-600">
          Blue: {patient.name}. Gray: CDC 2000 percentile curves for {patient.sex === 'male' ? 'boys' : 'girls'}, numbered on the right.
        </p>
      </div>

      <section className="bg-blue-50 p-4 rounded-lg border border-blue-200">
        <h3 className="text-sm font-medium text-gray-600">Summary for parents</h3>
        {summary ? (
          <>
            <p className="mt-1 font-semibold text-gray-900">{summary.title}</p>
            <p className="text-gray-900">{summary.text}</p>
          </>
        ) : <p className="mt-1 text-gray-900">There are no {label} measurements between ages 2 and 20 to plot.</p>}
        <p className="mt-2 text-sm text-gray-600">Talk to your child&apos;s care team about any questions.</p>
      </section>

      <DataTable
        caption={`${label} measurements`}
        columns={['Date', 'Age (years)', `${label} (${unit})`, 'Percentile']}
        rows={points.map((point, i) => ({
          key: i,
          cells: [point.date, point.age.toFixed(1), point.value, point.percentile === null ? 'Outside ages 2 to 20' : Math.round(point.percentile)],
        }))}
      />
    </div>
  );
}

export default function GrowthChart() {
  const [error, setError] = useState(() => new URLSearchParams(window.location.search).get('growth_error'));
  const [isLoading, setIsLoading] = useState(canSignIn);
  const [data, setData] = useState(null);

  useEffect(() => {
    let expiryTimer;
    let isCurrent = true;

    function expire() {
      setData(null);
      setError('session_expired');
    }

    async function load() {
      const session = await (await fetch(featureUrl('/growth-chart/session'))).json();
      if (!isCurrent) return;
      if (session.status === 'expired') expire();
      if (session.status !== 'active') return;
      expiryTimer = setTimeout(expire, session.seconds_left * 1000);
      const response = await fetch(featureUrl('/growth-chart/chart'));
      const body = await response.json();
      if (!isCurrent) return;
      if (response.ok) setData(body);
      else setError(body.detail);
    }

    // Keep the error out of the address, so a reload or a shared link doesn't show it again
    if (window.location.search) window.history.replaceState(null, '', window.location.pathname + window.location.hash);
    if (canSignIn) load().catch(() => setError('unreachable')).finally(() => setIsLoading(false));
    return () => {
      isCurrent = false;
      clearTimeout(expiryTimer);
    };
  }, []);

  async function signOut() {
    await fetch(featureUrl('/growth-chart/sign-out'), { method: 'POST' });
    window.location.reload();
  }

  return (
    <div className="space-y-6">
      <div>
        <h2 className="text-xl font-semibold text-gray-900">Growth Chart</h2>
        <p className="text-sm text-gray-600">Demo with synthetic data only. Not for clinical use.</p>
      </div>
      {error && (
        <div role="alert" className="bg-red-50 border border-red-200 text-red-700 px-4 py-3 rounded-lg">{errorText(error)}</div>
      )}
      {isLoading && <p role="status" className="text-gray-600">Loading growth chart...</p>}
      {!isLoading && (data ? <PatientChart data={data} onSignOut={signOut} /> : <LaunchOptions />)}
    </div>
  );
}
