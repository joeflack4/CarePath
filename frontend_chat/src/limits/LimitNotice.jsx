// What the chat says about the limit on questions: a counter as it gets close, and why asking is switched off.
// The counting time isn't in a live region, so a screen reader isn't told of it every second.
import { useEffect, useState } from 'react';
import { duration, localTime } from './words';

const EMERGENCY = 'In an emergency, call 911.';
const RULE = (limit) => `You can ask ${limit} questions an hour. Asking more blocks the chat for a while, longer each `
  + 'time, and in the end pauses it until an admin reviews it.';

const secondsTo = (ends) => Math.max(0, Math.ceil((ends - performance.now()) / 1000));

function TimeLeft({ ends }) {
  const [left, setLeft] = useState(() => secondsTo(ends));
  useEffect(() => {
    const timer = setInterval(() => setLeft(secondsTo(ends)), 250);
    return () => clearInterval(timer);
  }, [ends]);
  return <strong className="whitespace-nowrap font-semibold">{duration(left)}</strong>;
}

// Said once when it changes
function announcement(limit) {
  if (!limit) return '';
  const { state, used, limit: max, warn_at: warnAt, blocked_until: until } = limit.usage;
  if (state === 'paused') return `The chat is paused for this account. An admin has to review it. ${EMERGENCY}`;
  if (state === 'blocked') return `The chat is blocked for this account until ${localTime(until)}. ${EMERGENCY}`;
  if (limit.released) return 'You can ask again.';
  return used && used >= warnAt ? `${used} of ${max} questions used this hour.` : '';
}

function Box({ id, title, tone, children }) {
  return (
    <section aria-label="Question limit" className={`rounded-lg border-2 px-4 py-3 text-sm ${tone}`}>
      {/* The id is inside, so that a description of the Submit button is these words and not the region's name */}
      <div id={id}>
        <h3 className="text-base font-semibold"><span aria-hidden="true">⚠ </span>{title}</h3>
        {children}
      </div>
    </section>
  );
}

function Visible({ id, limit }) {
  if (!limit) return null;
  const { usage, ends, released } = limit;
  const { state, used, left, limit: max, warn_at: warnAt, blocked_until: until } = usage;
  if (state === 'paused') {
    return (
      <Box id={id} title="Chat paused" tone="border-red-600 bg-red-50 text-red-900">
        <p>This account went over the limit of questions too many times in a row. An admin has to review it before you can ask again.</p>
        <p className="mt-1">You can still read your history. <strong>{EMERGENCY}</strong></p>
      </Box>
    );
  }
  if (state === 'blocked') {
    return (
      <Box id={id} title="Chat blocked for now" tone="border-red-600 bg-red-50 text-red-900">
        <p>You asked more than {max} questions in an hour.</p>
        <p className="mt-1">You can ask again in <TimeLeft key={ends} ends={ends} />, at {localTime(until)}.</p>
        <p className="mt-1">You can still read your history. <strong>{EMERGENCY}</strong></p>
      </Box>
    );
  }
  if (released) return <p className="text-sm font-medium text-gray-800">You can ask again.</p>;
  if (!used || used < warnAt) return null;
  return (
    <Box id={id} title={`${used} of ${max} questions used this hour`} tone="border-amber-500 bg-amber-50 text-amber-950">
      {left === 0 && <p className="font-semibold">You have none left. Another question now would block the chat.</p>}
      <p>{RULE(max)}</p>
      {ends != null && <p className="mt-1">The count starts again in <TimeLeft key={ends} ends={ends} />.</p>}
    </Box>
  );
}

export default function LimitNotice({ id, limit }) {
  return (
    <>
      <p role="status" className="sr-only">{announcement(limit)}</p>
      <Visible id={id} limit={limit} />
    </>
  );
}
