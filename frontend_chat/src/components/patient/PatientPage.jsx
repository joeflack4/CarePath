// One patient: details, growth, labs and timeline, from one shared record.
import { useEffect, useRef, useState } from 'react';
import { featureUrl, sendSamples } from '../../services/api';
import { formatDay, formatPercentile, formatUnit } from '../../services/format';
import { goTo } from '../../services/navigate';
import useLive from '../../services/useLive';
import GrowthPanel, { OUTSIDE } from './GrowthPanel';
import LabPanel from './LabPanel';
import { linkButton, plainButton } from './Panel';
import Timeline from './Timeline';

const FIRST_PATIENT = 'MRN1001';
const NONE = new Set();

function Picker({ patients, mrn }) {
  const label = (p) => `${p.name}, ${p.age}`;
  return (
    <nav aria-label="Patients">
      <label className="block text-sm font-medium text-gray-700 sm:hidden">
        Patient
        <select value={mrn} onChange={(e) => goTo(`patient/${e.target.value}`)} className="mt-1 block w-full rounded-lg border border-gray-300 bg-white px-3 py-2 text-base">
          {patients.map((p) => <option key={p.mrn} value={p.mrn}>{label(p)}</option>)}
          {mrn === OUTSIDE && <option value={OUTSIDE}>Outside record</option>}
        </select>
      </label>
      <ul className="hidden flex-wrap gap-2 sm:flex">
        {patients.map((p) => (
          <li key={p.mrn}>
            <a
              href={`#patient/${p.mrn}`}
              aria-current={p.mrn === mrn ? 'page' : undefined}
              className={`block rounded-full border px-4 py-1.5 text-sm font-medium focus-visible:outline-3 focus-visible:outline-offset-2 focus-visible:outline-blue-300 ${p.mrn === mrn ? 'border-blue-600 bg-blue-600 text-white' : 'border-gray-300 bg-white text-gray-800 hover:bg-gray-50'}`}
            >
              {label(p)}
            </a>
          </li>
        ))}
      </ul>
    </nav>
  );
}

export default function PatientPage({ param, result, onAsk }) {
  const mrn = param || FIRST_PATIENT;
  const [patients, setPatients] = useState([]);

  useEffect(() => {
    fetch(featureUrl('/patient-record/patients'))
      .then((response) => response.json())
      .then(({ items }) => setPatients(items))
      .catch(() => {}); // The record below shows its own message
  }, []);

  return (
    <div className="space-y-5">
      <Picker patients={patients} mrn={mrn} />
      {/* The key starts each patient fresh, with nothing left over from the last one */}
      {mrn === OUTSIDE
        ? <OutsideRecord key={mrn} result={result} />
        : <Record key={mrn} mrn={mrn} result={result} onAsk={(question) => onAsk(mrn, question)} />}
    </div>
  );
}

function OutsideRecord({ result }) {
  return (
    <>
      <header>
        <h2 className="text-2xl font-bold text-gray-900">Outside record</h2>
        <p className="mt-1 max-w-prose text-gray-700">
          A synthetic patient from the public SMART sandbox. CarePath shows the growth chart but keeps nothing, so there are
          no labs or timeline.
        </p>
      </header>
      <GrowthPanel mrn={OUTSIDE} result={result} />
    </>
  );
}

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

function Record({ mrn, result, onAsk }) {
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

  const { patient, growth, labs, timeline } = data;
  const first = patient.name.split(' ')[0];
  const latest = labs.map((t) => t.results.at(-1));
  const outside = latest.filter((r) => r.abnormal).length;

  return (
    <>
      <header className="rounded-xl border border-gray-200 bg-white p-5">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div>
            <h2 className="text-2xl font-bold text-gray-900">{patient.name}</h2>
            <p className="mt-1 text-gray-700">
              {patient.age} years old, {patient.sex}. Born {formatDay(patient.birth_date)}. Record {patient.mrn}.
            </p>
          </div>
          {mrn.startsWith('MRN') && (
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
          <GrowthPanel mrn={mrn} firstName={first} adult={patient.age >= 20} result={result} onAsk={onAsk} />
          <LabPanel tests={labs} fresh={fresh} onAsk={onAsk} />
        </div>
        <Timeline events={timeline} fresh={fresh} />
      </div>
    </>
  );
}
