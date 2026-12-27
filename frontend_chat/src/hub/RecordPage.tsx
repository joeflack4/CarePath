// One record: why it was rejected, its text to fix and send again, its history and what it became.
import { useEffect, useState } from 'react';
import { Back, Notice, Panel } from '../agents/ui';
import { linkButton, plainButton, primaryButton } from '../components/patient/Panel';
import { formatTime } from '../services/format';
import useLive from '../services/useLive';
import { dismiss, fetchRecord, hubUrl, replay } from './api';
import { StatusBadge } from './bits';
import Editor from './Editor';
import { asLines, compare } from './text';
import type { Full, Reason } from './types';
import { goTo } from '../services/navigate';
import { hubHref, KIND, moving, recordHref, REJECTED_BY, STATUS } from './words';

export default function RecordPage({ id }: { id: string }) {
  const { data, error, paused, resume } = useLive(hubUrl(`/records/${encodeURIComponent(id)}`)) as {
    data: Full | null; error: string | null; paused: boolean; resume: () => void;
  };

  return (
    <div className="space-y-5">
      <Back href={hubHref}>All records</Back>
      {paused && <p className="text-sm text-gray-700">Live updates paused. <button type="button" className={linkButton} onClick={resume}>Resume</button></p>}
      {error && <Notice tone="bad" role="alert">The record could not be loaded: {error}</Notice>}
      {data ? <Record record={data} /> : !error && <p role="status" className="py-12 text-center text-gray-600">Loading the record…</p>}
    </div>
  );
}

function Reasons({ title, items, mark }: { title: string; items: Reason[]; mark: string }) {
  return (
    <>
      <h4 className="font-semibold text-gray-900">{title}</h4>
      <ul className="mt-1 mb-3 space-y-2 text-sm">
        {items.map((r, i) => (
          <li key={i} className="flex gap-2">
            <span aria-hidden="true">{mark}</span>
            <span>{r.where && <strong className="font-mono font-semibold">{r.where}: </strong>}{r.text}</span>
          </li>
        ))}
      </ul>
    </>
  );
}

/** Where the record stands, for someone who has just sent it or a new try */
function progress(record: Full): string {
  const say = (words: string) => (record.attempt > 1 ? `Try ${record.attempt}: ${words}` : words.charAt(0).toUpperCase() + words.slice(1));
  if (moving(record.status)) return say(`${STATUS[record.status].label.replace(/^\w/, (c) => c.toLowerCase())}. This page follows it.`);
  if (record.status === 'loaded') return say('loaded. It passed the checks and is in the database.');
  if (record.status === 'rejected') return say(`rejected. ${record.rejected_by ? REJECTED_BY[record.rejected_by] : ''}`);
  if (record.status === 'duplicate') return say('duplicate. The same record is stored already, so nothing changed.');
  if (record.status === 'replayed') return 'A newer try has taken this one’s place.';
  return 'A person decided not to fix this one.';
}

function Record({ record }: { record: Full }) {
  const shown = asLines(record.raw, record.kind);
  const [typed, setTyped] = useState<string | null>(null); // Until something is typed, the record's own text
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState('');
  const [dismissed, setDismissed] = useState(false);
  const open = record.status === 'rejected' && !dismissed;
  const text = typed ?? shown.text;

  async function act(work: () => Promise<void>) {
    if (busy) return;
    setBusy(true);
    setProblem('');
    try {
      await work();
    } catch (error) {
      setProblem((error as Error).message);
    } finally {
      setBusy(false);
    }
  }

  const send = () => act(async () => {
    const { id } = await replay(record.id, shown.back(text));
    goTo(recordHref(id).slice(1));
  });
  const leave = () => act(async () => {
    await dismiss(record.id);
    setDismissed(true);
  });

  return (
    <>
      <header>
        <h3 className="text-xl font-semibold break-words text-gray-900">{record.summary || `${KIND[record.kind].name}, line ${record.line}`}</h3>
        <p className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 text-sm text-gray-700">
          <StatusBadge status={record.status} />
          <span>{KIND[record.kind].name} ({KIND[record.kind].format}){record.file_name && `, from ${record.file_name}, line ${record.line}`}</span>
        </p>
      </header>
      <div role="status">
        <Notice tone={record.status === 'loaded' ? 'good' : record.status === 'rejected' ? 'bad' : 'info'}>{progress(record)}</Notice>
      </div>
      {record.replaced_by && <p><a className={linkButton} href={recordHref(record.replaced_by)}>Open the newer try</a></p>}
      {record.replay_of && <Changes before={record.replay_of} after={record} />}

      <Panel id="hub-text" title={open ? 'Fix it and send it again' : 'The text'} heading="h4">
        <div className="grid items-start gap-4 lg:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]">
          <div className="min-w-0">
            <Editor label={`The record’s text${record.kind === 'eligibility' ? '' : ', one segment on each line'}`} value={open ? text : shown.text} onChange={setTyped} readOnly={!open} />
            {open && (
              <div className="mt-3 flex flex-wrap items-center gap-3">
                <button type="button" className={primaryButton} onClick={() => void send()} aria-disabled={busy}>Replay</button>
                <button type="button" className={plainButton} onClick={() => void leave()} aria-disabled={busy}>Don’t fix it</button>
                {typed !== null && typed !== shown.text && <button type="button" className={linkButton} onClick={() => setTyped(null)}>Undo my changes</button>}
              </div>
            )}
            {problem && <div className="mt-3"><Notice tone="bad" role="alert">{problem}</Notice></div>}
          </div>
          <div className="min-w-0 break-words text-gray-800">
            {record.reasons.length > 0 && <Reasons title="Why it was rejected" items={record.reasons} mark="✕" />}
            {record.warnings.length > 0 && <Reasons title="Warnings" items={record.warnings} mark="!" />}
            {record.reasons.length + record.warnings.length === 0 && <p className="text-sm text-gray-600">Nothing wrong was found.</p>}
          </div>
        </div>
      </Panel>

      <div className="grid items-start gap-5 lg:grid-cols-2">
        <Panel id="hub-history" title="History" heading="h4">
          <ol className="space-y-2 text-sm">
            {record.events.map((event, i) => (
              <li key={i} className="flex flex-wrap gap-x-3">
                <time className="text-gray-600 tabular-nums" dateTime={event.at}>{new Date(event.at).toLocaleTimeString('en-US')}</time>
                <span className="font-medium text-gray-900">{STATUS[event.what as Full['status']]?.label ?? event.what.charAt(0).toUpperCase() + event.what.slice(1)}</span>
                <span className="text-gray-600">by {event.who}</span>
              </li>
            ))}
          </ol>
        </Panel>
        <Panel id="hub-attempts" title="Tries" heading="h4">
          <ul className="space-y-2 text-sm">
            {record.attempts.map((a) => (
              <li key={a.id} className="flex flex-wrap items-center gap-3">
                {a.id === record.id ? <strong className="text-gray-900">Try {a.attempt} (this one)</strong> : <a className={linkButton} href={recordHref(a.id)}>Try {a.attempt}</a>}
                <StatusBadge status={a.status} />
                <span className="text-gray-600">{formatTime(a.received_at)}</span>
              </li>
            ))}
          </ul>
        </Panel>
      </div>

      <Panel id="hub-fhir" title="What it became (FHIR)" heading="h4">
        {!record.resources?.length ? <p className="text-sm text-gray-700">No FHIR resources: it did not get that far.</p> : (
          <div className="space-y-2">
            {record.resources.map((resource, i) => (
              <details key={`${resource.resourceType}-${resource.id}-${i}`} open={i === 0} className="rounded-lg border border-gray-200">
                <summary className="cursor-pointer px-3 py-2 text-sm font-medium break-words text-gray-900 focus-visible:outline-3 focus-visible:outline-blue-300">
                  {resource.resourceType} {resource.id}
                </summary>
                <pre tabIndex={0} aria-label={`${resource.resourceType} as JSON`} className="max-h-96 overflow-auto border-t border-gray-200 bg-gray-50 p-3 font-mono text-xs text-gray-900">{JSON.stringify(resource, null, 2)}</pre>
              </details>
            ))}
          </div>
        )}
      </Panel>
    </>
  );
}

/** The text of the try before beside this one's: what a person changed */
function Changes({ before, after }: { before: string; after: Full }) {
  const [old, setOld] = useState<string | null>(null);
  useEffect(() => {
    let active = true;
    fetchRecord(before).then((r) => active && setOld(r.raw)).catch(() => {}); // Without it, there is no comparison
    return () => { active = false; };
  }, [before]);
  if (old === null) return null;
  const changes = compare(asLines(old, after.kind).text, asLines(after.raw, after.kind).text);
  const changed = changes.some((c) => c.mark !== ' ');
  return (
    <Panel id="hub-changes" title="What was changed" heading="h4">
      {!changed ? <p className="text-sm text-gray-700">The text was sent again unchanged.</p> : (
        <ul tabIndex={0} aria-label="Old and new text, line by line" className="overflow-x-auto rounded-lg border border-gray-200 py-1 font-mono text-[13px] leading-6">
          {changes.map((c, i) => (
            <li key={i} className={`w-max min-w-full px-3 whitespace-pre ${c.mark === '-' ? 'bg-red-50 text-red-900' : c.mark === '+' ? 'bg-green-50 text-green-900' : 'text-gray-600'}`}>
              <span className="inline-block w-20 font-sans text-xs font-semibold">{c.mark === '-' ? '− Before' : c.mark === '+' ? '+ After' : ''}</span>{c.line}
            </li>
          ))}
        </ul>
      )}
    </Panel>
  );
}
