// The number on a patient's Inbox tab. Asked for again when the page changes, and now and then while it's in use.
import { useCallback, useEffect, useRef, useState } from 'react';
import { fetchInbox } from './api';

const EVERY_MS = 30_000;
const IDLE_MS = 10 * 60 * 1000; // An open tab nobody uses shouldn't keep the server awake

/**
 * @param enabled - Only a patient has a count
 * @param page - The page shown. A new one asks again
 */
export default function useUnread(enabled: boolean, page: string) {
  const [unread, setUnread] = useState(0);
  const latest = useRef(0); // So that a slow, older answer doesn't replace a newer one

  const refresh = useCallback(() => {
    if (!enabled) return;
    const asked = ++latest.current;
    fetchInbox()
      .then((inbox) => { if (asked === latest.current) setUnread(inbox.unread); })
      .catch(() => {}); // The number can wait. The Inbox page says what went wrong
  }, [enabled]);

  useEffect(() => {
    refresh();
  }, [refresh, page]);

  useEffect(() => {
    if (!enabled) return undefined;
    let lastUsed = Date.now();
    const used = () => { lastUsed = Date.now(); };
    const timer = window.setInterval(() => {
      if (!document.hidden && Date.now() - lastUsed < IDLE_MS) refresh();
    }, EVERY_MS);
    const shown = () => {
      if (document.hidden) return;
      used();
      refresh();
    };
    document.addEventListener('visibilitychange', shown);
    window.addEventListener('pointermove', used);
    window.addEventListener('pointerdown', used);
    window.addEventListener('keydown', used);
    return () => {
      window.clearInterval(timer);
      document.removeEventListener('visibilitychange', shown);
      window.removeEventListener('pointermove', used);
      window.removeEventListener('pointerdown', used);
      window.removeEventListener('keydown', used);
    };
  }, [enabled, refresh]);

  return { unread, refresh };
}
