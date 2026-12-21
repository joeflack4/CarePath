// Lab feed: the health of the HL7 v2 feed, and each patient's results over time
import { useEffect, useState } from 'react';
import DataTable from './DataTable';
import Plot, { Line } from './Plot';
import { featureUrl } from '../services/api';

const REFRESH_MS = 3000;
const DAY_MS = 24 * 60 * 60 * 1000;
const STATUS = { processed: '✓ Processed', rejected: '✕ Rejected', duplicate: '⧉ Duplicate' };
const HIGH = ['H', 'HH'];
const LOW = ['L', 'LL'];

// Load a route now, every few seconds while the page is visible, and whenever `version` changes
function useLive(path, version) {
  const [data, setData] = useState(null);
  const [isFailing, setIsFailing] = useState(false);

  useEffect(() => {
    let isCurrent = true;
    async function load() {
      try {
        const response = await fetch(featureUrl(path));
        if (!response.ok) throw new Error(response.statusText);
        const body = await response.json();
        if (!isCurrent) return;
        setData(body);
        setIsFailing(false);
      } catch {
        if (isCurrent) setIsFailing(true);
      }
    }
    load();
    const timer = setInterval(() => { if (!document.hidden) load(); }, REFRESH_MS);
    return () => {
      isCurrent = false;
      clearInterval(timer);
    };
  }, [path, version]);

  return [data, isFailing];
}

const formatTime = (iso) => new Date(iso).toLocaleString([], { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' });

function Figure({ label, value }) {
  return (
    <div className="bg-white border border-gray-200 rounded-lg px-4 py-3">
      <dt className="text-xs text-gray-500">{label}</dt>
      <dd className="text-2xl font-semibold text-gray-900">{value}</dd>
    </div>
  );
}

function SampleSender({ onSent }) {
  const [isSending, setIsSending] = useState(false);
  const [sent, setSent] = useState([]);
  const [error, setError] = useState(null);

  async function send() {
    setIsSending(true);
    setError(null);
    try {
      const response = await fetch(featureUrl('/lab-feed/samples'), { method: 'POST' });
      const body = await response.json();
      if (!response.ok) throw new Error(body.detail);
      setSent(body);
      onSent();
    } catch (err) {
      setError(err.message);
    } finally {
      setIsSending(false);
    }
  }

  return (
    <div className="space-y-3">
      <button
        onClick={send}
        disabled={isSending}
        className="bg-blue-600 hover:bg-blue-700 text-white px-6 py-2 rounded-lg font-medium transition-colors disabled:opacity-50"
      >
        Send sample messages
      </button>
      <div role="status" className="text-sm text-gray-700">
        {error && <p className="text-red-700">{error}</p>}
        {!error && sent.length > 0 && (
          <>
            <p>
              Sent {sent.length} messages. The feed answered AA for accepted, AE for a mistake in the message, or AR for a
              message it doesn&apos;t take:
            </p>
            <ul className="mt-1 space-y-1">
              {sent.map(({ label, ack_code: code }) => (
                <li key={label}><span className="font-mono font-semibold">{code}</span> {label}</li>
              ))}
            </ul>
          </>
        )}
      </div>
    </div>
  );
}

function FeedHealth({ report }) {
  const { totals, timing, rejections, hourly, recent, max_messages: maxMessages } = report;
  return (
    <div className="space-y-6">
      <dl className="grid grid-cols-2 sm:grid-cols-3 gap-3">
        <Figure label="Messages received" value={totals.received} />
        <Figure label="Processed" value={totals.processed} />
        <Figure label="Rejected" value={totals.rejected} />
        <Figure label="Duplicates" value={totals.duplicate} />
        <Figure label="Average delay" value={`${timing.average_delay_s ?? '–'} s`} />
        <Figure label="Longest delay" value={`${timing.longest_delay_s ?? '–'} s`} />
      </dl>
      <p className="text-sm text-gray-600">
        {timing.last_received ? `Last message: ${formatTime(timing.last_received)}. ` : 'No messages yet. '}
        Delay is from when the lab sent a message to when it arrived. Processing takes {timing.average_processing_ms ?? '–'} ms
        on average. The latest {maxMessages} messages are kept.
      </p>
      <DataTable
        caption="Recent messages"
        columns={['Received', 'Status', 'Answer', 'Reason']}
        rows={recent.map((message) => ({
          key: message.id,
          cells: [new Date(message.received_at).toLocaleTimeString(), STATUS[message.status], message.ack_code, message.error || '–'],
        }))}
      />
      <DataTable
        caption="Why messages were rejected"
        columns={['Reason', 'Answer', 'Count', 'Last seen']}
        rows={rejections.map((item) => ({
          key: item.error + item.ack_code,
          cells: [item.error, item.ack_code, item.count, formatTime(item.last_seen)],
        }))}
      />
      <DataTable
        caption="Messages per hour"
        columns={['Hour', 'Received', 'Processed', 'Rejected', 'Duplicates']}
        rows={hourly.map((item) => ({
          key: item.hour,
          cells: [formatTime(item.hour), item.received, item.processed, item.rejected, item.duplicate],
        }))}
      />
    </div>
  );
}

// What the page needs from a FHIR Observation
function readObservation(observation) {
  const [{ low, high }] = observation.referenceRange;
  const flag = observation.interpretation?.[0].coding[0];
  return {
    id: observation.id,
    time: Date.parse(observation.effectiveDateTime),
    value: observation.valueQuantity?.value ?? null,
    text: observation.valueQuantity ? `${observation.valueQuantity.value} ${observation.valueQuantity.unit}` : observation.valueString,
    unit: low.unit,
    low: low.value,
    high: high.value,
    flag: flag?.code,
    flagName: flag?.display ?? '–',
    isCorrected: observation.status === 'corrected',
  };
}

// High points up, low points down and normal is round, so color isn't the only difference
function Marker({ x, y, flag, isCorrected }) {
  const shared = { className: `${flag === 'N' ? 'fill-blue-600' : 'fill-red-700'} stroke-white`, strokeWidth: 1.5 };
  let shape = <circle cx={x} cy={y} r={5} {...shared} />;
  if (HIGH.includes(flag)) shape = <path d={`M${x},${y - 8}l7,12h-14z`} {...shared} />;
  else if (LOW.includes(flag)) shape = <path d={`M${x},${y + 8}l7,-12h-14z`} {...shared} />;
  else if (flag === 'A') shape = <path d={`M${x},${y - 7}l7,7l-7,7l-7,-7z`} {...shared} />;
  return (
    <>
      {isCorrected && <circle cx={x} cy={y} r={11} fill="none" className="stroke-gray-700" strokeWidth={1.5} />}
      {shape}
    </>
  );
}

function Key({ children, ...marker }) {
  return (
    <span className="inline-flex items-center gap-1">
      <svg width={24} height={24} aria-hidden="true"><Marker x={12} y={12} {...marker} /></svg>
      {children}
    </span>
  );
}

function TrendPlot({ name, results }) {
  const plotted = results.filter((result) => result.value !== null).reverse(); // Oldest first
  if (plotted.length === 0) return <p className="text-gray-600">There are no numbers to plot.</p>;

  const { low, high } = plotted.at(-1);
  const values = [low, high, ...plotted.map((result) => result.value)];
  const margin = (Math.max(...values) - Math.min(...values)) * 0.1;
  const firstDay = new Date(plotted[0].time).setHours(0, 0, 0, 0);
  const lastDay = new Date(plotted.at(-1).time + DAY_MS).setHours(0, 0, 0, 0);
  const days = Math.round((lastDay - firstDay) / DAY_MS);
  const step = Math.ceil(days / 5);
  return (
    <>
      <Plot
        label={`${name} over time: ${plotted.length} results, with the reference range ${low} to ${high} shaded. The table below has the same values.`}
        height={300}
        xDomain={[firstDay, lastDay]}
        yDomain={[Math.min(...values) - margin, Math.max(...values) + margin]}
        xTicks={Array.from({ length: Math.floor(days / step) + 1 }, (_, i) => {
          const day = firstDay + i * step * DAY_MS;
          return { value: day, label: new Date(day).toLocaleDateString([], { month: 'short', day: 'numeric' }) };
        })}
        xTitle="Date"
        yTitle={`${name} (${plotted.at(-1).unit})`}
        points={plotted.map((result) => ({
          x: result.time,
          y: result.value,
          title: `${result.text}, ${result.flagName}${result.isCorrected ? ', corrected' : ''}`,
          detail: formatTime(result.time),
        }))}
      >
        {({ x, y, left, right }) => (
          <>
            <rect x={left} width={right - left} y={y(high)} height={y(low) - y(high)} className="fill-green-600/15" />
            <Line positions={plotted.map((result) => [x(result.time), y(result.value)])} className="stroke-gray-400" strokeWidth={2} />
            {plotted.map((result) => <Marker key={result.id} x={x(result.time)} y={y(result.value)} {...result} />)}
          </>
        )}
      </Plot>
      <p className="mt-2 flex flex-wrap items-center gap-x-4 text-xs text-gray-600">
        <Key flag="N">Normal</Key>
        <Key flag="H">High</Key>
        <Key flag="L">Low</Key>
        <Key flag="N" isCorrected>Corrected</Key>
        <span className="inline-flex items-center gap-1"><span className="w-5 h-3 bg-green-600/15" />Reference range</span>
      </p>
    </>
  );
}

function Results({ version }) {
  const [patientId, setPatientId] = useState('');
  const [loinc, setLoinc] = useState('2823-3');
  const [patients] = useLive('/lab-feed/patients', version);
  const [tests] = useLive('/lab-feed/tests');
  const patient = patients?.find((p) => String(p.id) === patientId) ?? patients?.[0];
  const [bundle] = useLive(`/lab-feed/fhir/Observation?${new URLSearchParams({ patient: patient?.id ?? '0', code: loinc })}`, version);
  if (!patient || !tests || !bundle) return <p role="status" className="text-gray-600">Loading results...</p>;

  const results = bundle.entry.map(({ resource }) => readObservation(resource));
  const name = tests.find((test) => test.loinc === loinc).name.split(' [')[0];
  const selectStyle = 'w-full px-4 py-2 border border-gray-300 rounded-lg bg-white focus:ring-2 focus:ring-blue-500 focus:border-blue-500 outline-none';
  return (
    <div className="space-y-6">
      <div className="grid sm:grid-cols-2 gap-4">
        <label className="block text-sm font-medium text-gray-700">
          Patient
          <select value={patient.id} onChange={(e) => setPatientId(e.target.value)} className={selectStyle}>
            {patients.map((p) => (
              <option key={p.id} value={p.id}>{p.family_name}, {p.given_name} ({p.results} results, {p.abnormal} abnormal)</option>
            ))}
          </select>
        </label>
        <label className="block text-sm font-medium text-gray-700">
          Test
          <select value={loinc} onChange={(e) => setLoinc(e.target.value)} className={selectStyle}>
            {tests.map((test) => <option key={test.loinc} value={test.loinc}>{test.name.split(' [')[0]} ({test.panel})</option>)}
          </select>
        </label>
      </div>
      {results.length === 0 ? <p className="text-gray-600">This patient has no results for this test yet.</p> : (
        <>
          <div className="bg-white p-4 rounded-lg border border-gray-200"><TrendPlot name={name} results={results} /></div>
          <DataTable
            caption={`${name} results`}
            columns={['Observed', 'Value', 'Reference range', 'Flag', 'Status']}
            rows={results.map((result) => ({
              key: result.id,
              cells: [
                formatTime(result.time),
                result.text,
                `${result.low} to ${result.high}`,
                <span className={result.flag && result.flag !== 'N' ? 'font-semibold text-red-700' : ''}>{result.flagName}</span>,
                result.isCorrected ? 'Corrected' : 'Final',
              ],
            }))}
          />
        </>
      )}
    </div>
  );
}

export default function LabFeed() {
  const [version, setVersion] = useState(0); // Goes up when messages are sent, to refresh at once
  const [report, isFailing] = useLive('/lab-feed/report', version);

  return (
    <div className="space-y-8">
      <div>
        <h2 className="text-xl font-semibold text-gray-900">Lab Feed</h2>
        <p className="text-sm text-gray-600">
          Lab results arrive as HL7 v2 messages and are served as FHIR. Demo with synthetic data only. Refreshes every few seconds.
        </p>
      </div>
      {isFailing && (
        <div role="alert" className="bg-red-50 border border-red-200 text-red-700 px-4 py-3 rounded-lg">
          The feed can&apos;t be reached. Trying again every few seconds.
        </div>
      )}
      <section className="space-y-4">
        <h3 className="text-lg font-semibold text-gray-900">Feed health</h3>
        <SampleSender onSent={() => setVersion((v) => v + 1)} />
        {report ? <FeedHealth report={report} /> : <p role="status" className="text-gray-600">Loading feed...</p>}
      </section>
      <section className="space-y-4">
        <h3 className="text-lg font-semibold text-gray-900">Results</h3>
        <Results version={version} />
      </section>
    </div>
  );
}
