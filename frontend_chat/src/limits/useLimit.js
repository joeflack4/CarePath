// Where the signed-in account stands with its limit on questions. It's the account's, whichever patient is picked.
// The server gives it in seconds from now, which are counted on the page's own steady clock, not the computer's.
import { useCallback, useEffect, useRef, useState } from 'react';
import { fetchLimits } from '../services/api';

// The time that `usage` speaks of has run out: a new hour, or a block that is over
const over = ({ usage }) => ({
  usage: { ...usage, state: 'ok', used: 0, left: usage.limit, resets_in: null, blocked_until: null, blocked_for: null },
  ends: null,
  released: usage.state === 'blocked',
});

export default function useLimit() {
  const [limit, setLimit] = useState(null); // {usage, ends, released}, or null when nothing is known
  const asked = useRef(0);
  const shown = useRef(0);

  /**
   * Call this when a request is made, and what it returns when the request has its answer.
   * An answer to an older request than the one shown is ignored.
   * `from` is when the server counted the seconds, if that wasn't just now.
   */
  const track = useCallback(() => {
    const number = ++asked.current;
    return (usage, from = performance.now()) => {
      if (number < shown.current) return;
      shown.current = number;
      const seconds = usage?.state === 'blocked' ? usage.blocked_for : usage?.resets_in;
      setLimit((old) => usage && {
        usage,
        ends: seconds == null ? null : from + seconds * 1000,
        // Kept when the server confirms it, until a question is counted
        released: usage.state === 'ok' && (old?.usage.state === 'blocked' || (!!old?.released && !usage.used)),
      });
    };
  }, []);

  // A failure leaves things as they are: without an answer the chat works as it always has
  const refresh = useCallback(() => {
    const show = track();
    fetchLimits().then(({ usage }) => show(usage)).catch(() => {});
  }, [track]);

  useEffect(() => {
    if (limit?.ends == null) return undefined;
    const timer = setTimeout(() => {
      setLimit(over(limit));
      refresh();
    }, Math.max(0, limit.ends - performance.now()));
    return () => clearTimeout(timer);
  }, [limit, refresh]);

  // Ask when the chat is opened, and on coming back to it: another tab or an admin may have changed things,
  // and the page's clock can stand still while the computer sleeps
  useEffect(() => {
    refresh();
    const again = () => { if (!document.hidden && window.location.hash.startsWith('#chat')) refresh(); };
    document.addEventListener('visibilitychange', again);
    window.addEventListener('hashchange', again);
    return () => {
      document.removeEventListener('visibilitychange', again);
      window.removeEventListener('hashchange', again);
    };
  }, [refresh]);

  return { limit, track, refresh };
}
