// The code matches of an ended case: who allowed each, on what evidence, which results came from it, and a way to undo it.
import { useState } from 'react';
import { plainButton, primaryButton } from '../components/patient/Panel';
import { undoMatch } from './api';
import { EvidenceList } from './CaseView';
import { count, time } from './format';
import type { CodeMatch } from './types';
import { Badge, DataTable, ErrorNote, Notice, Panel } from './ui';

function Results({ match }: { match: CodeMatch }) {
  if (match.results.length === 0) return <p className="text-sm text-gray-700">No result in the record comes from this match.</p>;
  return (
    <DataTable caption={match.undone ? `Results taken back with ${match.local_code}` : `Results read with ${match.local_code}`}
      columns={['Test', 'Value', 'Taken', match.undone ? 'Now' : 'If you undo it']}>
      {match.results.map((r) => (
        <tr key={r.id}>
          <td>{r.test}</td><td>{r.value}</td><td>{time(r.taken_at)}</td>
          <td>{r.goes_back_to ? `Back to ${r.goes_back_to}` : 'Out of the record'}</td>
        </tr>
      ))}
    </DataTable>
  );
}

interface MatchProps {
  caseId: string;
  match: CodeMatch;
  onChange: () => void;
  onUndone?: () => void; // Told only when undoing worked
}

export function Match({ caseId, match, onChange, onUndone }: MatchProps) {
  const [asking, setAsking] = useState(false);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<unknown>(null);
  const undone = match.undone?.finished ? match.undone : null;

  async function undo() {
    setBusy(true);
    setProblem(null);
    try {
      await undoMatch(caseId, match.local_code);
      setAsking(false);
      onUndone?.();
    } catch (e) {
      setProblem(e);
    }
    setBusy(false);
    onChange();
  }

  return (
    <li className="min-w-0 space-y-3">
      <p className="flex flex-wrap items-center gap-2 text-gray-900">
        <span className="font-semibold break-words">{match.local_code} stands for {match.test} ({match.standard_code})</span>
        {undone && <Badge tone="warn">Undone</Badge>}
      </p>
      <p className="text-sm text-gray-800">
        {match.approved_by ? `Approved by ${match.approved_by === 'You' ? 'you' : match.approved_by}` : 'Nobody was asked, because this tool was set to on'}, {time(match.at)}.
        {undone && ` Undone by ${undone.by === 'You' ? 'you' : undone.by}, ${time(undone.at)}.`}
      </p>
      <details>
        <summary className="cursor-pointer text-sm font-medium text-blue-700">The evidence<span className="sr-only"> for {match.local_code}</span></summary>
        <div className="mt-2 space-y-2">
          <p className="text-sm break-words text-gray-800">The agent’s reason: {match.reason}</p>
          <EvidenceList evidence={match.evidence} />
        </div>
      </details>
      <Results match={match} />
      {undone && <Notice tone="plain">The lab’s message counts as rejected again. It can go through once somebody knows what {match.local_code} means.</Notice>}
      {problem !== null && <ErrorNote error={problem} />}
      {!undone && !asking && <button type="button" className={plainButton} onClick={() => setAsking(true)}>Undo this match</button>}
      {!undone && asking && (
        <div role="group" aria-label={`Undo ${match.local_code}?`} className="space-y-3 rounded-lg border border-amber-500 bg-amber-50 p-4">
          <p className="text-sm text-gray-900">
            {match.results.length === 0
              ? 'There are no results to take back. This undoes the match itself. It can’t be reversed here.'
              : `This takes back ${count(match.results.length, 'result')}, as listed above. It can’t be reversed here.`}
          </p>
          <div className="flex flex-wrap gap-3">
            <button type="button" autoFocus className={primaryButton} disabled={busy} onClick={() => void undo()}>{busy ? 'Undoing…' : 'Yes, undo it'}</button>
            <button type="button" className={plainButton} disabled={busy} onClick={() => setAsking(false)}>Keep it</button>
          </div>
        </div>
      )}
    </li>
  );
}

export default function CodeMatches({ caseId, matches, onChange }: { caseId: string; matches: CodeMatch[]; onChange: () => void }) {
  if (matches.length === 0) return null;
  return (
    <Panel heading="h4" id="matches" title="Code matches in this case">
      <ul className="space-y-6">
        {matches.map((m) => <Match key={`${m.local_code}-${m.standard_code}`} caseId={caseId} match={m} onChange={onChange} />)}
      </ul>
    </Panel>
  );
}
