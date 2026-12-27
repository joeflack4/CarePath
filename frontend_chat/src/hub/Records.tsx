// The records, newest first. To begin with, only those that need a person.
import { useState } from 'react';
import { DataTable, Notice, Panel } from '../agents/ui';
import { linkButton, plainButton } from '../components/patient/Panel';
import { formatTime } from '../services/format';
import useLive from '../services/useLive';
import { hubUrl } from './api';
import { StatusBadge } from './bits';
import type { Kind, Status, Summary } from './types';
import { KIND, KINDS, recordHref, STATUS } from './words';

export interface Filter { kind: Kind | ''; status: Status | '' }

const PAGE = 25;
const MOST = 200; // The most one call gives
const select = 'rounded-lg border border-gray-300 bg-white px-3 py-2 text-sm text-gray-900 focus-visible:outline-3 focus-visible:outline-blue-300';

export default function Records({ filter, onFilter }: { filter: Filter; onFilter: (filter: Filter) => void }) {
  const [limit, setLimit] = useState(PAGE);
  const { data, error, paused, resume } = useLive(hubUrl('/records', { kind: filter.kind || undefined, status: filter.status || undefined, limit })) as {
    data: { records: Summary[]; more: boolean } | null; error: string | null; paused: boolean; resume: () => void;
  };
  // While more are loading, keep showing what was there
  const key = `${filter.kind}/${filter.status}`;
  const [last, setLast] = useState<{ key: string; data: typeof data }>({ key, data: null });
  if (data && data !== last.data) setLast({ key, data });
  const shown = data ?? (last.key === key ? last.data : null);
  const needs = filter.status === 'rejected';

  function change(next: Partial<Filter>) {
    setLimit(PAGE);
    onFilter({ ...filter, ...next });
  }

  return (
    <Panel id="hub-records" title={needs ? 'Records that need a person' : 'Records'}>
      <div className="mb-4 flex flex-wrap items-end gap-3">
        <label className="text-sm text-gray-700">
          <span className="block font-medium">Show</span>
          <select className={select} value={filter.status} onChange={(event) => change({ status: event.target.value as Filter['status'] })}>
            <option value="rejected">Needs a person</option>
            <option value="">All records</option>
            {(Object.keys(STATUS) as Status[]).filter((s) => s !== 'rejected').map((s) => <option key={s} value={s}>{STATUS[s].label}</option>)}
          </select>
        </label>
        <label className="text-sm text-gray-700">
          <span className="block font-medium">Kind</span>
          <select className={select} value={filter.kind} onChange={(event) => change({ kind: event.target.value as Filter['kind'] })}>
            <option value="">All kinds</option>
            {KINDS.map((k) => <option key={k} value={k}>{KIND[k].name}</option>)}
          </select>
        </label>
      </div>
      {paused && <p className="mb-3 text-sm text-gray-700">Live updates paused. <button type="button" className={linkButton} onClick={resume}>Resume</button></p>}
      {error && <div className="mb-3"><Notice tone="bad" role="alert">The records could not be loaded: {error}</Notice></div>}
      {!shown ? !error && <p role="status" className="text-sm text-gray-600">Loading the records…</p> : shown.records.length === 0 ? (
        <p className="text-sm text-gray-700">
          {needs ? 'Nothing needs a person. Send a file with mistakes to try it. ' : 'No records yet. Send a file above. '}
          {needs && <button type="button" className={linkButton} onClick={() => change({ status: '' })}>Show all records</button>}
        </p>
      ) : (
        <>
          {/* On a phone each record is a block of its own, or the columns get too narrow to read */}
          <div className="max-sm:[&_table]:block max-sm:[&_tbody]:block max-sm:[&_td]:block max-sm:[&_td]:py-0.5 max-sm:[&_thead]:sr-only max-sm:[&_tr]:block max-sm:[&_tr]:py-2">
          <DataTable caption="Records" columns={['Record', 'Status', 'Why', 'Received']}>
            {shown.records.map((r) => (
              <tr key={r.id}>
                <td>
                  <a className={linkButton} href={recordHref(r.id)}>{r.summary || `${KIND[r.kind].name}, line ${r.line}`}</a>
                  <span className="block text-gray-600">{KIND[r.kind].name}{r.file_name && `, ${r.file_name}`}{r.attempt > 1 && `, try ${r.attempt}`}</span>
                </td>
                <td className="whitespace-nowrap"><StatusBadge status={r.status} /></td>
                <td className="sm:min-w-56">
                  {r.reasons.map((reason) => reason.text).join(' ')}
                  {r.reasons.length === 0 && r.warnings.length > 0 && `Warning: ${r.warnings.map((w) => w.text).join(' ')}`}
                </td>
                <td className="whitespace-nowrap text-gray-600">{formatTime(r.received_at)}</td>
              </tr>
            ))}
          </DataTable>
          </div>
          {shown.more && (limit < MOST
            ? <button type="button" className={`${plainButton} mt-3`} onClick={() => setLimit(limit + PAGE)}>Show more</button>
            : <p className="mt-3 text-sm text-gray-600">These are the newest {MOST}. Choose a status or a kind to find others.</p>)}
        </>
      )}
    </Panel>
  );
}
