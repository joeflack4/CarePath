// What waits for a person: approvals, handed over cases, unusual results and patients' requests.
import { useEffect, useRef, useState, type FormEvent } from 'react';
import { linkButton, plainButton, primaryButton } from '../components/patient/Panel';
import { checkWords, closeItem, fetchReviewScenarios, lookForResult, runReview } from './api';
import { EvidenceList } from './CaseView';
import { Match } from './CodeMatches';
import { count, modelName, money, seconds, time } from './format';
import { caseHref } from './route';
import { SecondOpinion } from './SecondOpinion';
import type { CheckedWords, CloseHow, Habits, QueueItem, QueueKind, Review, ReviewOutcome, SecondOpinion as Opinion, Urgency } from './types';
import { Badge, ErrorNote, Loading, Notice, Panel } from './ui';
import useLoad from './useLoad';

const KINDS: Record<QueueKind, string> = {
  approval: 'Approval needed', handover: 'Handed over', result: 'New results', request: 'Patient request', check: 'Match checked again',
};

const URGENCY: Record<Urgency, { tone: 'bad' | 'warn' | 'plain'; label: string }> = {
  urgent: { tone: 'bad', label: 'Urgent' },
  soon: { tone: 'warn', label: 'Soon' },
  routine: { tone: 'plain', label: 'Routine' },
};

const about = (item: QueueItem) => [item.patient_name ?? item.mrn, time(item.created_at)].filter(Boolean).join(', ');

const quote = 'border-l-4 border-gray-300 pl-3 break-words whitespace-pre-wrap text-gray-900';
const part = 'text-sm font-semibold text-gray-900';

/** The person's own words. The server checks them as it does the model's, and sends only what passed */
function OwnWords({ id, start, busy, onSend }: { id: string; start: string; busy: boolean; onSend: () => void }) {
  const [text, setText] = useState(start);
  const [checked, setChecked] = useState<CheckedWords | null>(null);
  const [checking, setChecking] = useState(false);
  const [error, setError] = useState<unknown>(null);

  async function check(event: FormEvent) {
    event.preventDefault();
    setChecking(true);
    setError(null);
    try {
      setChecked(await checkWords(id, text));
    } catch (e) {
      setError(e);
    }
    setChecking(false);
  }

  const failed = checked?.checks.filter((c) => !c.ok) ?? [];
  return (
    <form onSubmit={(event) => void check(event)} className="space-y-3 rounded-lg border border-gray-200 p-3">
      <label htmlFor={`words-${id}`} className={`block ${part}`}>Your words for the patient</label>
      <textarea
        id={`words-${id}`} rows={5} maxLength={1000} value={text} disabled={checking}
        onChange={(event) => { setText(event.target.value); setChecked(null); }}
        className="w-full rounded-lg border border-gray-400 bg-white px-3 py-2 text-sm text-gray-900 focus-visible:outline-3 focus-visible:outline-offset-2 focus-visible:outline-blue-300"
      />
      <div role="status">
        {checked?.passed && <p className="text-sm text-gray-800">Your words passed the {checked.checks.length} checks.</p>}
        {failed.length > 0 && <p className="text-sm text-gray-800">{count(failed.length, 'check')} failed, so this can’t be sent yet. Change the words and check again.</p>}
      </div>
      {failed.length > 0 && <EvidenceList evidence={failed} />}
      {error !== null && <ErrorNote error={error} doing="save" />}
      {checked?.passed
        ? <button type="button" className={primaryButton} disabled={busy} onClick={onSend}>Send your words</button>
        : <button type="submit" className={plainButton} disabled={busy || checking || !text.trim()}>{checking ? 'Checking…' : 'Check your words'}</button>}
    </form>
  );
}

function ResultReview({ id, review, busy, onClose }: { id: string; review: Review; busy: boolean; onClose: (how: CloseHow) => void }) {
  const [writing, setWriting] = useState(false);
  return (
    <div className="space-y-4">
      <ul aria-label="Results" className="divide-y divide-gray-200 rounded-lg border border-gray-200">
        {review.results.map((r, i) => (
          <li key={`${r.test}-${i}`} className="flex flex-wrap items-center justify-between gap-x-4 gap-y-1 px-3 py-2 text-sm">
            <span className="min-w-0">
              <span className="font-medium text-gray-900">{r.test}: {r.shown}</span>
              <span className="block text-gray-600">{r.range ? `Range ${r.range}` : 'No range came with it'}</span>
              {!!r.earlier?.length && <span className="block text-gray-600">Before, newest first: {r.earlier.join(', ')}</span>}
            </span>
            <span className="flex flex-wrap gap-1">
              {r.flags.length === 0 ? <Badge>Not flagged</Badge> : r.flags.map((f) => <Badge key={f} tone="warn">{f}</Badge>)}
            </span>
          </li>
        ))}
      </ul>

      {review.draft === null
        ? <Notice tone="warn">Nothing the model wrote passed the checks, so there is no draft. You can send the standard wording.</Notice>
        : (
          <div className="space-y-2">
            <p className={part}>The model’s draft for the patient</p>
            <p className={quote}>{review.draft}</p>
          </div>
        )}
      {review.checks.length > 0 && (
        <div className="space-y-2">
          <p className={part}>What the server checked</p>
          <EvidenceList evidence={review.checks} />
        </div>
      )}
      <div className="space-y-2">
        <p className={part}>The standard wording</p>
        <p className={quote}>{review.standard}</p>
      </div>
      {review.second_opinion && <ResultOpinion opinion={review.second_opinion} />}
      <p className="text-sm break-words text-gray-600">
        Model: {modelName(review.model)}. {count(review.attempts, 'try', 'tries')}, cost {money(review.cost_usd)}.
      </p>

      <div className="flex flex-wrap gap-2">
        {review.draft !== null && (
          <button type="button" className={primaryButton} disabled={busy} onClick={() => onClose('send_draft')}>Send this to the patient</button>
        )}
        <button type="button" className={plainButton} disabled={busy} onClick={() => onClose('send_standard')}>Send the standard wording</button>
        <button type="button" className={plainButton} disabled={busy} aria-expanded={writing} onClick={() => setWriting(!writing)}>Change the words</button>
        <button type="button" className={plainButton} disabled={busy} onClick={() => onClose('dont_send')}>Close without sending</button>
      </div>
      {writing && <OwnWords id={id} start={review.draft ?? review.standard} busy={busy} onSend={() => onClose('send_own')} />}
    </div>
  );
}

function ResultOpinion({ opinion }: { opinion: Opinion }) {
  const effect = opinion.rules ? 'The fixed rules had asked for a person already.'
    : opinion.needs_person ? 'So these results wait for you, and the patient hasn’t heard yet.' : 'So the patient heard at once.';
  return <SecondOpinion opinion={opinion} about="a nurse should see these results first" effect={effect} />;
}

function OpenItem({ item, busy, looking, onClose, onLook, onChange, onUndone }: {
  item: QueueItem; busy: boolean; looking: boolean; onClose: (how: CloseHow) => void; onLook: () => void;
  onChange: () => void; onUndone: (results: number) => void;
}) {
  const heading = `item-${item.id}`;
  const urgency = URGENCY[item.urgency];
  const canMark = item.kind === 'handover' || item.kind === 'request' || item.kind === 'check';
  return (
    <li aria-labelledby={heading} className="min-w-0 space-y-3 rounded-xl border border-gray-200 bg-white p-4 sm:p-5">
      <div>
        <p className="flex flex-wrap gap-2">
          <Badge tone={urgency.tone}>{urgency.label}</Badge>
          <Badge tone="info">{KINDS[item.kind]}</Badge>
        </p>
        <h5 id={heading} className="mt-2 text-lg font-semibold break-words text-gray-900">{item.title}</h5>
        <p className="break-words text-gray-800">{item.reason}</p>
        <p className="mt-1 text-sm text-gray-600">{about(item)}</p>
      </div>
      {item.review && <ResultReview id={item.id} review={item.review} busy={busy} onClose={onClose} />}
      {item.match && item.case_id && (
        <div className="space-y-3">
          <ul aria-label="The match">
            <Match caseId={item.case_id} match={item.match} onChange={onChange} onUndone={() => onUndone(item.match?.results.length ?? 0)} />
          </ul>
        </div>
      )}
      {(item.case_id || canMark) && (
        <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
          {item.to === 'clinic' && (
            <button type="button" className={primaryButton} disabled={busy} aria-describedby={heading} onClick={onLook}>
              {looking ? 'The agent is looking…' : 'Have the agent look for it'}
            </button>
          )}
          {canMark && (
            <button type="button" className={plainButton} disabled={busy} aria-describedby={heading} onClick={() => onClose('done')}>Mark as done</button>
          )}
          {item.case_id && <a className={linkButton} href={caseHref(item.case_id)} aria-describedby={heading}>Open the case</a>}
        </div>
      )}
    </li>
  );
}

function TryIt({ onRan }: { onRan: () => void }) {
  const scenarios = useLoad('review-scenarios', fetchReviewScenarios);
  const [picked, setPicked] = useState('');
  const [sending, setSending] = useState(false);
  const [outcome, setOutcome] = useState<ReviewOutcome | null>(null);
  const [error, setError] = useState<unknown>(null);
  const scenario = scenarios.data?.find((s) => s.id === picked) ?? scenarios.data?.[0];

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (!scenario) return;
    setSending(true);
    setOutcome(null);
    setError(null);
    try {
      setOutcome(await runReview(scenario.id));
      onRan();
    } catch (e) {
      setError(e);
    }
    setSending(false);
  }

  return (
    <Panel heading="h4" id="review-try" title="Try it">
      <p className="mb-3 max-w-prose text-sm text-gray-700">
        Have a made-up lab send new results. Fixed rules decide whether they are routine or need a person first.
      </p>
      {!scenarios.data && (scenarios.error
        ? <ErrorNote error={scenarios.error} onRetry={scenarios.reload} />
        : <p role="status" className="text-sm text-gray-600">Loading the choices…</p>)}
      {scenarios.data && !scenario && <p className="text-sm text-gray-700">There is nothing to try.</p>}
      {scenario && (
        <form onSubmit={(event) => void submit(event)} className="flex flex-wrap items-end gap-3">
          <div className="min-w-0 flex-1 basis-64">
            <label htmlFor="review-scenario" className="mb-1 block text-sm font-semibold text-gray-900">What the lab sends</label>
            <select
              id="review-scenario"
              value={scenario.id}
              onChange={(event) => setPicked(event.target.value)}
              className="w-full rounded-lg border border-gray-400 bg-white px-3 py-2 text-sm text-gray-900 focus-visible:outline-3 focus-visible:outline-offset-2 focus-visible:outline-blue-300"
            >
              {scenarios.data?.map((s) => <option key={s.id} value={s.id}>{s.title} ({s.patient_name})</option>)}
            </select>
          </div>
          <button type="submit" className={primaryButton} disabled={sending}>{sending ? 'Sending…' : 'Have the lab send it'}</button>
        </form>
      )}
      <div role="status" className={outcome ? 'mt-3' : 'sr-only'}>
        {sending && <span className="sr-only">The lab is sending it.</span>}
        {outcome && (outcome.sent ? (
          <Notice tone="good">
            Routine, so the standard wording went to {outcome.patient_name}’s inbox at once.{' '}
            <a className={linkButton} href={`#inbox/${encodeURIComponent(outcome.mrn)}`}>See the inbox</a>
          </Notice>
        ) : (
          <Notice tone="warn">
            {outcome.second_opinion && !outcome.second_opinion.rules ? 'The fixed rules call it routine, but Jev asks for a person' : 'Unusual'}, so
            it waits in the list below. Nothing has been sent to {outcome.patient_name} yet.
          </Notice>
        ))}
        {outcome?.sent && outcome.second_opinion && (
          <div className="mt-3 rounded-lg border border-gray-200 p-3">
            <ResultOpinion opinion={outcome.second_opinion} />
          </div>
        )}
      </div>
      {error !== null && <div className="mt-3"><ErrorNote error={error} doing="save" /></div>}
    </Panel>
  );
}

// People who are asked often start to approve without reading. So show them how they decide
function YourDecisions({ habits }: { habits: Habits }) {
  return (
    <Panel heading="h4" id="decisions" title="How you decide">
      <dl className="flex flex-wrap gap-x-10 gap-y-3">
        {[
          ['Decided', String(habits.count)],
          ['Of these, refused or not sent as written', String(habits.refused)],
          ['Half were decided within', seconds(habits.median_seconds ?? 0)],
          [`Approved in under ${habits.quick_seconds} seconds`, String(habits.too_quick)],
        ].map(([name, value]) => (
          <div key={name} className="flex flex-col-reverse">
            <dt className="text-sm text-gray-700">{name}</dt>
            <dd className="text-2xl font-semibold tabular-nums text-gray-900">{value}</dd>
          </div>
        ))}
      </dl>
      {habits.too_quick > 0 && (
        <div className="mt-3">
          <Notice tone="warn">
            {count(habits.too_quick, 'approval was', 'approvals were')} given too quickly to have read the evidence. A wrong code match changes how every later result is read.
          </Notice>
        </div>
      )}
    </Panel>
  );
}

const done = (how: CloseHow, name: string): string => ({
  done: 'Marked as done.',
  send_draft: `Sent the draft to ${name}’s inbox.`,
  send_own: `Sent your words to ${name}’s inbox.`,
  send_standard: `Sent the standard wording to ${name}’s inbox.`,
  dont_send: 'Closed. Nothing was sent.',
})[how];

interface Props {
  queue: ReturnType<typeof useLoad<{ items: QueueItem[]; open: number; decisions?: Habits }>>;
}

export default function QueuePage({ queue }: Props) {
  const { data, error, reload } = queue;
  const [busy, setBusy] = useState(false);
  const [looking, setLooking] = useState<string | null>(null);
  const [note, setNote] = useState('');
  const [problem, setProblem] = useState<(Error & { status?: number }) | null>(null);
  const noted = useRef<HTMLParagraphElement>(null);
  const open = data?.items.filter((i) => i.state === 'open') ?? [];
  const closed = data?.items.filter((i) => i.state === 'closed') ?? [];

  // The item leaves the list with its buttons, so take the keyboard to what happened
  useEffect(() => {
    if (note) noted.current?.focus();
  }, [note]);

  async function close(item: QueueItem, how: CloseHow) {
    setBusy(true);
    setNote('');
    setProblem(null);
    try {
      await closeItem(item.id, how);
      setNote(done(how, item.patient_name ?? 'the patient'));
    } catch (e) {
      setProblem(e as Error & { status?: number });
    }
    reload();
    setBusy(false);
  }

  async function look(item: QueueItem) {
    setBusy(true);
    setLooking(item.id);
    setNote('');
    setProblem(null);
    try {
      const { case_id: found } = await lookForResult(item.id);
      if (found) window.location.assign(caseHref(found));
      else setNote('The lab sent no message for this patient that was rejected and fits. So the lab may never have sent it: please ask them.');
    } catch (e) {
      setProblem(e as Error & { status?: number });
    }
    reload();
    setLooking(null);
    setBusy(false);
  }

  return (
    <>
      <div>
        <h3 className="text-xl font-semibold text-gray-900">Queue</h3>
        <p className="mt-1 max-w-prose text-gray-700">
          What waits for a person, most urgent first. This queue is only yours: other visitors have their own.
        </p>
      </div>

      <TryIt onRan={reload} />

      <p ref={noted} tabIndex={-1} role="status" className={note ? 'rounded-lg border border-blue-300 bg-blue-50 px-4 py-3 text-sm text-blue-900' : 'sr-only'}>{note}</p>
      {problem && (problem.status === 409
        ? <Notice tone="warn" role="alert">{problem.message.includes('paused') ? problem.message : 'That one was closed already. The list shown is the latest.'}</Notice>
        : <ErrorNote error={problem} doing="save" />)}
      {error && <ErrorNote error={error} onRetry={reload} />}
      {!data && !error && <Loading what="the queue" />}

      {data && (
        <section aria-labelledby="open-title" className="space-y-3">
          <h4 id="open-title" className="text-lg font-semibold text-gray-900">Open</h4>
          {open.length === 0
            ? <Notice tone="plain">Nothing is waiting.</Notice>
            : (
              <ul aria-labelledby="open-title" className="space-y-3">
                {open.map((item) => (
                  <OpenItem
                    key={item.id} item={item} busy={busy} looking={looking === item.id}
                    onClose={(how) => void close(item, how)} onLook={() => void look(item)}
                    onChange={reload} onUndone={(results) => setNote(results ? 'Undid the match. Its results were taken back.' : 'Undid the match. There were no results to take back.')}
                  />
                ))}
              </ul>
            )}
        </section>
      )}

      {data?.decisions && data.decisions.count > 0 && <YourDecisions habits={data.decisions} />}

      {closed.length > 0 && (
        <details className="rounded-xl border border-gray-200 bg-white px-5 py-3">
          <summary className="cursor-pointer font-semibold text-gray-900">Closed ({closed.length})</summary>
          <ul aria-label="Closed items" className="mt-2 divide-y divide-gray-100">
            {closed.map((item) => (
              <li key={item.id} className="py-3 text-sm">
                <p className="font-medium break-words text-gray-900">{item.title}</p>
                <p className="break-words text-gray-800">{item.resolution ?? 'Closed'}</p>
                <p className="text-gray-600">{KINDS[item.kind]}, {about(item)}</p>
                {item.case_id && <a className={linkButton} href={caseHref(item.case_id)}>Open the case<span className="sr-only">: {item.title}</span></a>}
              </li>
            ))}
          </ul>
        </details>
      )}
    </>
  );
}
