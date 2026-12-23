// The admin's list of accounts that the chat's limit has stopped, with a way to let each one ask again.
import { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { Badge, ErrorNote, Loading, Notice } from '../agents/ui';
import useLoad from '../agents/useLoad';
import { plainButton, primaryButton } from '../components/patient/Panel';
import { formatTime } from '../services/format';
import { fetchStopped, unblock, type StoppedAccount } from './adminApi';

const nameOf = ({ account }: StoppedAccount) =>
  account.role === 'admin' ? 'The admin' : account.name || account.mrn || 'A patient';

/** 3725 becomes "1 h 2 min 5 s" */
function duration(seconds: number): string {
  const hours = Math.floor(seconds / 3600);
  const minutes = Math.floor((seconds % 3600) / 60);
  return [hours && `${hours} h`, (hours || minutes) && `${minutes} min`, `${seconds % 60} s`].filter(Boolean).join(' ');
}

/** Whole seconds since `start`, a performance.now() time, so that the computer's clock doesn't matter */
function useSecondsSince(start: number): number {
  const [now, setNow] = useState(start);
  useEffect(() => {
    const timer = window.setInterval(() => setNow(performance.now()), 1000);
    return () => window.clearInterval(timer);
  }, []);
  return Math.max(0, Math.floor((now - start) / 1000));
}

function Confirm({ item, busy, onCancel, onConfirm }: {
  item: StoppedAccount; busy: boolean; onCancel: () => void; onConfirm: () => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  // Closing it while it's still on the page gives the keyboard back to where it was
  useLayoutEffect(() => {
    const element = dialog.current!;
    element.showModal();
    return () => element.close();
  }, []);

  return (
    <dialog ref={dialog} aria-labelledby="unblock-title" aria-describedby="unblock-words"
      onCancel={(e) => { e.preventDefault(); if (!busy) onCancel(); }}
      className="m-auto w-[min(28rem,calc(100%-2rem))] rounded-xl bg-white p-5 shadow-xl backdrop:bg-gray-900/50">
      <h3 id="unblock-title" className="text-lg font-semibold break-words text-gray-900">Unblock {nameOf(item)}?</h3>
      <p id="unblock-words" className="mt-2 text-gray-700">
        Visitor {item.visitor} can ask the chat again at once. Its count of questions and earlier blocks is forgotten.
      </p>
      <div className="mt-4 flex flex-wrap justify-end gap-2">
        <button type="button" className={plainButton} disabled={busy} onClick={onCancel}>Cancel</button>
        <button type="button" className={primaryButton} disabled={busy} onClick={onConfirm}>
          {busy ? 'Unblocking…' : 'Yes, unblock'}
        </button>
      </div>
    </dialog>
  );
}

function List({ items, received, onEnded, onUnblock }: {
  items: StoppedAccount[]; received: number; onEnded: () => void; onUnblock: (item: StoppedAccount) => void;
}) {
  const passed = useSecondsSince(received);
  const left = (item: StoppedAccount) => Math.max(0, (item.blocked_for ?? 0) - passed);
  const ended = items.some((item) => item.state === 'blocked' && left(item) === 0);
  useEffect(() => {
    if (ended) onEnded();
  }, [ended, onEnded]);

  return (
    <ul aria-label="Blocked and paused accounts" className="divide-y divide-gray-200 rounded-xl border border-gray-200 bg-white">
      {items.map((item) => (
        <li key={item.id} aria-labelledby={`limit-${item.id}`} className="flex flex-wrap items-start justify-between gap-3 p-4">
          <div className="min-w-0 space-y-1">
            <p className="flex flex-wrap items-center gap-2">
              <span id={`limit-${item.id}`} className="font-semibold break-words text-gray-900">{nameOf(item)}</span>
              <Badge tone={item.state === 'paused' ? 'bad' : 'warn'}>{item.state === 'paused' ? 'Paused' : 'Blocked'}</Badge>
            </p>
            <p className="text-sm break-words text-gray-800">{item.reason}.</p>
            <dl className="grid grid-cols-[auto_1fr] gap-x-3 text-sm text-gray-600">
              <dt>Visitor</dt>
              <dd className="font-mono break-all">{item.visitor}</dd>
              <dt>Since</dt>
              <dd>{formatTime(item.since)}</dd>
              <dt>Until</dt>
              <dd className="text-gray-900">
                {item.state === 'paused' || !item.blocked_until
                  ? 'An admin unblocks it'
                  : `${formatTime(item.blocked_until)} (${duration(left(item))} left)`}
              </dd>
            </dl>
          </div>
          <button type="button" className={plainButton} onClick={() => onUnblock(item)}
            aria-label={`Unblock ${nameOf(item)}, visitor ${item.visitor}`}>Unblock</button>
        </li>
      ))}
    </ul>
  );
}

export default function LimitsPage() {
  const { data, error, reload } = useLoad('limits', async () => {
    const items = await fetchStopped();
    return { items, received: performance.now(), at: new Date() };
  });
  const [chosen, setChosen] = useState<StoppedAccount | null>(null);
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState('');
  const [failure, setFailure] = useState('');
  const result = useRef<HTMLDivElement>(null);

  // The button that was used is gone with its row, so the keyboard goes to what happened
  useEffect(() => {
    if (done || failure) result.current?.focus();
  }, [done, failure]);

  function choose(item: StoppedAccount) {
    setDone('');
    setFailure('');
    setChosen(item);
  }

  async function confirm(item: StoppedAccount) {
    setBusy(true);
    try {
      await unblock(item.id);
      setDone(`Unblocked ${nameOf(item)}, visitor ${item.visitor}.`);
    } catch (caught) {
      const { status, message } = caught as Error & { status?: number };
      setFailure(status === 404
        ? `${nameOf(item)} wasn’t blocked any more, so there was nothing to unblock.`
        : `${nameOf(item)} could not be unblocked: ${message.charAt(0).toLowerCase()}${message.slice(1)}. Try again.`);
    }
    setChosen(null);
    setBusy(false);
    reload();
  }

  return (
    <div className="space-y-4">
      <header className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <h2 className="text-2xl font-bold text-gray-900">Limits</h2>
          <p className="mt-1 max-w-prose text-gray-700">
            An account that asks the chat more than its hourly limit (20 questions on the live site) is blocked for 1 hour,
            then 2, 6 and 24 hours if it soon happens again. The fifth time, it’s paused until an admin unblocks it.
          </p>
          <p className="mt-1 max-w-prose text-sm text-gray-600">
            An account is counted apart at each address. The visitor code stands for the address, which is never shown.
          </p>
        </div>
        <div className="flex items-center gap-3">
          {data && <p className="text-sm text-gray-600">Checked at {data.at.toLocaleTimeString('en-US')}</p>}
          <button type="button" className={plainButton} onClick={reload}>Refresh</button>
        </div>
      </header>

      <div ref={result} tabIndex={-1} className="outline-none empty:hidden">
        {done && <Notice tone="good" role="status">{done}</Notice>}
        {failure && <Notice tone="bad" role="alert">{failure}</Notice>}
      </div>
      {error && <ErrorNote error={error} onRetry={reload} />}
      {!data && !error && <Loading what="the list" />}
      {data && data.items.length === 0 && (
        <p className="rounded-xl border border-gray-200 bg-white p-5 text-gray-800">Nobody is blocked or paused.</p>
      )}
      {data && data.items.length > 0 && (
        <List items={data.items} received={data.received} onEnded={reload} onUnblock={choose} />
      )}

      {chosen && <Confirm item={chosen} busy={busy} onCancel={() => setChosen(null)} onConfirm={() => void confirm(chosen)} />}
    </div>
  );
}
