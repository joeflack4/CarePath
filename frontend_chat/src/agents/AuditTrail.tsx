// The FHIR records of a case: who did what, and where each result came from. Loaded only when somebody opens it.
import { useState } from 'react';
import { plainButton } from '../components/patient/Panel';
import { fetchAuditTrail } from './api';
import { time } from './format';
import type { AuditResource } from './types';
import { DataTable, ErrorNote, Loading, Panel } from './ui';
import useLoad from './useLoad';

const what = (r: AuditResource) => (r.resourceType === 'AuditEvent'
  ? `${r.subtype?.[0]?.display ?? 'Something'}${r.outcome === '0' ? '' : ', and it failed'}`
  : `Where ${r.target?.[0]?.reference.replace(/\/_history\/.*/, '')} came from`);

function Trail({ caseId }: { caseId: string }) {
  const { data, error, reload } = useLoad(`audit/${caseId}`, () => fetchAuditTrail(caseId));
  if (!data) return error ? <ErrorNote error={error} onRetry={reload} /> : <Loading what="the audit trail" />;
  const found = data.entry.map((e) => e.resource);
  if (found.length === 0) return <p className="text-sm text-gray-700">Nothing was changed or decided in this case.</p>;
  return (
    <div className="space-y-3">
      <DataTable caption="Audit trail" columns={['When', 'What', 'Who', 'FHIR']}>
        {found.map((r) => (
          <tr key={r.id}>
            <td>{time(r.recorded)}</td><td>{what(r)}</td>
            <td>{r.agent.map((a) => a.who.display).join('; ')}</td><td>{r.resourceType}</td>
          </tr>
        ))}
      </DataTable>
      <details>
        <summary className="cursor-pointer text-sm font-medium text-blue-700">As a FHIR Bundle</summary>
        <pre tabIndex={0} className="mt-2 max-h-96 overflow-auto rounded-lg bg-gray-100 p-3 text-xs break-words whitespace-pre-wrap text-gray-900">
          {JSON.stringify(data, null, 2)}
        </pre>
      </details>
    </div>
  );
}

export default function AuditTrail({ caseId }: { caseId: string }) {
  const [open, setOpen] = useState(false);
  return (
    <Panel heading="h4" id="audit" title="Audit trail">
      <p className="mb-3 text-sm text-gray-800">Each change and each decision, in the FHIR standard’s records for this. It’s only ever added to.</p>
      {open ? <Trail caseId={caseId} /> : <button type="button" className={plainButton} onClick={() => setOpen(true)}>Show the audit trail</button>}
    </Panel>
  );
}
