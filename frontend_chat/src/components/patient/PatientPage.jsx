// One patient: details, growth, labs and timeline, from one shared record.
import { useEffect, useRef, useState } from 'react';
import { featureUrl, hasSamples, sendSamples } from '../../services/api';
import { formatDay, formatPercentile, formatUnit } from '../../services/format';
import useLive from '../../services/useLive';
import GrowthPanel from './GrowthPanel';
import LabPanel from './LabPanel';
import { linkButton, plainButton } from './Panel';
import Timeline from './Timeline';

const NONE = new Set();

/** What arrived since the page opened: result ids with versions, and the ids of their timeline events. */
function useArrivals(data) {
  const seen = useRef(null);
  const [arrived, setArrived] = useState({ fresh: NONE, message: '' });
  useEffect(() => {
    if (!data) return;
    const results = data.labs.flatMap((t) => t.results.map((r) => ({ ...r, key: `${r.id}:${r.version}`, test: t.name })));
    const keys = new Set([...results.map((r) => r.key), ...data.timeline.map((e) => e.id)]);
    const before = seen.current;
    seen.current = keys;
    if (!before) return;
    const added = [...keys].filter((key) => !before.has(key));
    if (!added.length) return;
    const outside = results.filter((r) => added.includes(r.key) && r.abnormal);
    const count = results.filter((r) => added.includes(r.key)).length;
    setArrived((old) => ({
      fresh: new Set([...old.fresh, ...added]),
      message: `${count} new lab result${count === 1 ? '' : 's'} arrived${outside.length ? `. Outside the reference range: ${outside.map((r) => r.test).join(', ')}` : ''}.`,
    }));
  }, [data]);
  return arrived;
}

export default function PatientPage({ mrn, onAsk }) {
  const { data, error, paused, resume } = useLive(featureUrl(`/patient-record/patients/${encodeURIComponent(mrn)}`));
  const { fresh, message } = useArrivals(data);
  const [sending, setSending] = useState(false);
  const [problem, setProblem] = useState(null);

  async function send() {
    setSending(true);
    setProblem(null);
    try {
      await sendSamples(mrn);
    } catch (e) {
      setProblem(e.message);
    } finally {
      setSending(false);
    }
  }

  if (!data) {
    return error
      ? <p role="alert" className="rounded-lg border border-red-200 bg-red-50 px-4 py-3 text-red-800">This record could not be opened: {error}.</p>
      : <p className="py-24 text-center text-gray-600">Loading the record…</p>;
  }

  const { patient, growth, labs, timeline, appointments } = data;
  const first = patient.name.split(' ')[0];
  const latest = labs.map((t) => t.results.at(-1));
  const outside = latest.filter((r) => r.abnormal).length;

  return (
    <div className="space-y-5">
      <header className="rounded-xl border border-gray-200 bg-white p-5">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div>
            <h2 className="text-2xl font-bold text-gray-900">{patient.name}</h2>
            <p className="mt-1 text-gray-700">
              {patient.age} years old, {patient.sex}. Born {formatDay(patient.birth_date)}. Record {patient.mrn}.
            </p>
          </div>
          {hasSamples(mrn) && (
            <button type="button" className={plainButton} onClick={send} disabled={sending}>
              {sending ? 'Sending…' : 'Send a sample lab result'}
            </button>
          )}
        </div>
        <dl className="mt-5 grid grid-cols-2 gap-x-6 gap-y-4 lg:grid-cols-4">
          {growth.map((fact) => (
            <div key={fact.measure}>
              <dt className="text-sm text-gray-600">{fact.name}</dt>
              <dd className="text-xl font-semibold text-gray-900">{fact.value} <span className="text-base font-normal">{formatUnit(fact.unit)}</span></dd>
              <dd className="text-sm text-gray-700">{formatPercentile(fact.percentile) || formatDay(fact.date)}</dd>
            </div>
          ))}
          <div>
            <dt className="text-sm text-gray-600">Lab tests</dt>
            <dd className="text-xl font-semibold text-gray-900">{labs.length}</dd>
            <dd className={`text-sm ${outside ? 'font-medium text-red-700' : 'text-gray-700'}`}>
              {outside ? `${outside} outside ${outside === 1 ? 'its' : 'their'} range` : 'None outside range'}
            </dd>
          </div>
        </dl>
      </header>

      <p role="status" className={message ? 'rounded-lg border border-blue-200 bg-blue-50 px-4 py-3 text-sm text-blue-900' : 'sr-only'}>{message}</p>
      {problem && <p role="alert" className="rounded-lg border border-amber-300 bg-amber-50 px-4 py-3 text-sm text-amber-950">{problem}</p>}
      {paused && (
        <p className="text-sm text-gray-700">
          Live updates paused. <button type="button" className={linkButton} onClick={resume}>Resume</button>
        </p>
      )}

      <div className="grid items-start gap-5 lg:grid-cols-[minmax(0,1fr)_20rem]">
        <div className="min-w-0 space-y-5">
          <GrowthPanel mrn={mrn} firstName={first} adult={patient.age >= 20} onAsk={onAsk} />
          <LabPanel tests={labs} fresh={fresh} onAsk={onAsk} />
        </div>
        <Timeline events={timeline} appointments={appointments} fresh={fresh} />
      </div>
    </div>
  );
}
