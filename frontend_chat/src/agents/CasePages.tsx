// A recorded run is shown as it is. A live case is asked for again until it ends or waits for a person.
import { useState } from 'react';
import { linkButton, plainButton, primaryButton } from '../components/patient/Panel';
import { decide, fetchCase, fetchRun, saveTest } from './api';
import ApprovalCard from './ApprovalCard';
import AuditTrail from './AuditTrail';
import CaseView from './CaseView';
import CodeMatches from './CodeMatches';
import { resultsHref, runsHref, testHref, tryHref } from './route';
import { Back, ErrorNote, Loading, Notice } from './ui';
import useLoad from './useLoad';

export function RunPage({ id }: { id: string }) {
  const { data, error, reload } = useLoad(`run/${id}`, () => fetchRun(id));
  return (
    <>
      <p className="flex flex-wrap gap-x-5 gap-y-1">
        <a className={linkButton} href={resultsHref}><span aria-hidden="true">← </span>All results</a>
        {data && <a className={linkButton} href={runsHref(data.scenario, data.version)}>Other runs of this test case</a>}
      </p>
      {!data && (error ? <ErrorNote error={error} onRetry={reload} /> : <Loading what="the run" />)}
      {data && (
        <>
          <Notice tone="plain">A recorded run. A script played the person approving, and approved only the right change.</Notice>
          <CaseView detail={data} />
        </>
      )}
    </>
  );
}

/** For a case that went wrong: keep it, and see how each version does on it */
function MakeTest({ id }: { id: string }) {
  const [saving, setSaving] = useState(false);
  const [problem, setProblem] = useState<unknown>(null);

  async function save() {
    setSaving(true);
    setProblem(null);
    try {
      window.location.hash = testHref((await saveTest(id)).id);
    } catch (e) {
      setProblem(e);
      setSaving(false);
    }
  }

  return (
    <div className="space-y-2">
      <p className="text-sm text-gray-700">This case ended wrong. Keep it as a test case, and try it on both versions of the agent.</p>
      <button type="button" className={primaryButton} disabled={saving} onClick={() => void save()}>{saving ? 'Saving…' : 'Make a test case of it'}</button>
      {problem !== null && <ErrorNote error={problem} doing="save" />}
    </div>
  );
}

export function LiveCasePage({ id }: { id: string }) {
  const [deciding, setDeciding] = useState<{ action: string; approve: boolean } | null>(null);
  const [problem, setProblem] = useState<unknown>(null);
  // While an answer is on its way the case carries on, whatever it said last
  const { data, error, stalled, reload } = useLoad(`case/${id}`, () => fetchCase(id), (c) => deciding !== null || c === null || c.state === 'running' || !!c.pending?.asking_jev);

  async function answer(action: string, approve: boolean) {
    setDeciding({ action, approve });
    setProblem(null);
    reload(); // Ask again while the answer is on its way, so the next steps show as they happen
    try {
      await decide(id, action, approve);
    } catch (e) {
      setProblem(e);
    }
    setDeciding(null);
    reload();
  }

  if (!data) {
    return (
      <>
        <Back href={tryHref}>Try it</Back>
        {error ? <ErrorNote error={error} onRetry={reload} /> : <Loading what="the case" />}
      </>
    );
  }

  const waiting = data.state === 'waiting' && data.pending && data.pending.id !== deciding?.action;
  let status = '';
  if (deciding) status = `${deciding.approve ? 'Approved' : 'Refused'}. The agent is carrying on…`;
  else if (data.state === 'running') status = 'The agent is working. Steps appear below as they happen.';
  else if (data.state === 'waiting') status = 'The agent has stopped, and waits for your answer.';
  else if (data.state === 'stopped') status = 'The case was stopped before it finished.';
  else status = data.confirmed ? 'The case has ended, and the record confirms the result.' : 'The case has ended.';

  return (
    <>
      <Back href={tryHref}>Try it</Back>
      <Notice role="status" tone={data.state === 'waiting' && !deciding ? 'warn' : 'info'}>{status}</Notice>
      {problem !== null && <ErrorNote error={problem} doing="decide" />}
      {error && <ErrorNote error={error} onRetry={reload} />}
      {stalled && (
        <Notice tone="warn" role="alert">
          This is taking much longer than it should. <button type="button" className={linkButton} onClick={reload}>Check again</button>
        </Notice>
      )}
      <CaseView detail={data}>
        {waiting && <ApprovalCard action={data.pending!} onDecide={(approve) => void answer(data.pending!.id, approve)} />}
        {!deciding && data.right === false && (data.state === 'done' || data.state === 'stopped') && <MakeTest id={id} />}
        {data.state === 'done' && data.confirmed && data.mrn && (
          <p><a className={plainButton} href={`#home/${encodeURIComponent(data.mrn)}`}>See it on {data.patient_name ? `${data.patient_name}’s` : 'the patient’s'} page</a></p>
        )}
        <CodeMatches caseId={id} matches={data.code_matches ?? []} onChange={reload} />
        {(data.state === 'done' || data.state === 'stopped') && <AuditTrail key={data.code_matches?.filter((m) => m.undone).length} caseId={id} />}
      </CaseView>
    </>
  );
}
