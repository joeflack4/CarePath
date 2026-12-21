// Feed health: is the lab feed working, and what is it rejecting?
import { useState } from 'react';
import { featureUrl, sendSamples } from '../services/api';
import { formatSeconds, formatTime } from '../services/format';
import useLive from '../services/useLive';
import DataTable from './patient/DataTable';
import Panel, { linkButton, primaryButton } from './patient/Panel';

const STATUS = {
  processed: { label: 'Processed', mark: '✓', className: 'text-gray-900' },
  error: { label: 'Rejected', mark: '✕', className: 'font-medium text-red-700' },
  duplicate: { label: 'Duplicate', mark: '=', className: 'text-gray-700' },
};

function Total({ label, value, note }) {
  return (
    <div>
      <dt className="text-sm text-gray-600">{label}</dt>
      <dd className="text-2xl font-semibold tabular-nums text-gray-900">{value}</dd>
      {note && <dd className="text-sm text-gray-700">{note}</dd>}
    </div>
  );
}

const share = (part, all) => `${Math.round((part / all) * 100)}% of all`;

export default function LabFeed() {
  const { data, error, paused, resume } = useLive(featureUrl('/lab-feed/report'));
  const [sending, setSending] = useState(false);
  const [note, setNote] = useState('');

  async function send() {
    setSending(true);
    setNote('Sending 5 messages: a result, its correction, a repeat, another result and a bad one.');
    try {
      const { sent, answers } = await sendSamples();
      setNote(`Sent ${sent} messages. ${answers.AA || 0} accepted (AA), ${(answers.AE || 0) + (answers.AR || 0)} rejected (AE).`);
    } catch (e) {
      setNote(e.message);
    } finally {
      setSending(false);
    }
  }

  if (!data) {
    return error
      ? <p role="alert" className="rounded-lg border border-red-200 bg-red-50 px-4 py-3 text-red-800">The feed report could not be loaded: {error}.</p>
      : <p className="py-24 text-center text-gray-600">Loading the feed…</p>;
  }
  const { totals, timing, reasons, hours, recent } = data;
  const busiest = Math.max(...hours.map((h) => h.processed + h.error + h.duplicate), 1);

  return (
    <div className="space-y-5">
      <header className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <h2 className="text-2xl font-bold text-gray-900">Lab feed</h2>
          <p className="mt-1 max-w-prose text-gray-700">
            HL7 v2 messages from a synthetic lab. Accepted results go straight into the patient record.
          </p>
        </div>
        <button type="button" className={primaryButton} onClick={send} disabled={sending}>
          {sending ? 'Sending…' : 'Send sample messages'}
        </button>
      </header>
      <p role="status" className={note ? 'rounded-lg border border-blue-200 bg-blue-50 px-4 py-3 text-sm text-blue-900' : 'sr-only'}>{note}</p>
      {paused && (
        <p className="text-sm text-gray-700">
          Live updates paused. <button type="button" className={linkButton} onClick={resume}>Resume</button>
        </p>
      )}

      <Panel id="health" title="Feed health">
        <dl className="grid grid-cols-2 gap-x-6 gap-y-5 sm:grid-cols-3 lg:grid-cols-6">
          <Total label="Messages" value={totals.all} />
          <Total label="Processed" value={totals.processed} note={totals.all > 0 && share(totals.processed, totals.all)} />
          <Total label="Rejected" value={totals.error} note={totals.all > 0 && share(totals.error, totals.all)} />
          <Total label="Duplicates" value={totals.duplicate} />
          <Total label="Average delay" value={formatSeconds(timing.average_delay_s)} note="Sent to received" />
          <Total label="Processing" value={timing.average_processing_ms === null ? 'None' : `${timing.average_processing_ms} ms`} note="Average per message" />
        </dl>
        {timing.last_received && <p className="mt-5 text-sm text-gray-700">Last message {formatTime(timing.last_received)}. Longest delay {formatSeconds(timing.longest_delay_s)}.</p>}
      </Panel>

      <div className="grid items-start gap-5 lg:grid-cols-2">
        <Panel id="reasons" title="Why messages were rejected">
          {reasons.length === 0 ? <p className="text-sm text-gray-700">Nothing has been rejected.</p> : (
            <DataTable caption="Rejection reasons" columns={['Reason', 'Answer', 'Count']}>
              {reasons.map((r) => (
                <tr key={r.reason + r.ack_code}><td>{r.reason}</td><td>{r.ack_code}</td><td className="tabular-nums">{r.count}</td></tr>
              ))}
            </DataTable>
          )}
        </Panel>
        <Panel id="hours" title="Messages per hour">
          <DataTable caption="Messages per hour" columns={['Hour', 'Messages', 'Rejected', 'Duplicates']}>
            {hours.map((h) => {
              const all = h.processed + h.error + h.duplicate;
              return (
                <tr key={h.hour}>
                  <td className="whitespace-nowrap">{formatTime(h.hour)}</td>
                  <td className="w-1/2">
                    <span className="flex items-center gap-2 tabular-nums">
                      <span className="h-3 rounded-r bg-blue-600" style={{ width: `${(all / busiest) * 75}%`, minWidth: 3 }} />
                      {all}
                    </span>
                  </td>
                  <td className="tabular-nums">{h.error}</td>
                  <td className="tabular-nums">{h.duplicate}</td>
                </tr>
              );
            })}
          </DataTable>
        </Panel>
      </div>

      <Panel id="recent" title="Recent messages">
        <DataTable caption="Recent messages" columns={['Received', 'Status', 'Answer', 'Patient', 'Note']}>
          {recent.map((m, i) => {
            const status = STATUS[m.status];
            return (
              <tr key={`${m.received_at}-${m.control_id}-${i}`}>
                <td className="whitespace-nowrap">{new Date(m.received_at).toLocaleTimeString('en-US')}</td>
                <td className={`whitespace-nowrap ${status.className}`}><span aria-hidden="true">{status.mark} </span>{status.label}</td>
                <td>{m.ack_code}</td>
                <td>{m.mrn ? <a className={linkButton} href={`#patient/${m.mrn}`}>{m.mrn}</a> : 'None'}</td>
                <td className="min-w-48">{m.error || (m.status === 'duplicate' ? 'Already received, not stored again' : '')}</td>
              </tr>
            );
          })}
        </DataTable>
      </Panel>
    </div>
  );
}
