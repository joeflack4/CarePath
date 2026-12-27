// As services/useLive, but careful with a hub that is paid for while it's up and may take a minute to start: one request
// at a time, often only while something is moving, not while the tab is hidden, and not after 10 minutes without input.
import { useEffect, useRef, useState } from 'react';
import { request } from '../services/api';

const MOVING_MS = 4000; // Two open tabs stay well under HUB_READS_PER_MINUTE
const STILL_MS = 10_000;
const IDLE_MS = 10 * 60 * 1000;
const INPUT = ['pointermove', 'pointerdown', 'keydown', 'scroll', 'touchstart'];

/**
 * @param url - What to load
 * @param moving - Whether to ask again soon. Given the latest answer
 * @param wake - A new number asks at once, and goes on again after a pause
 */
export default function usePoll<T>(url: string, moving: (data: T) => boolean, wake: number) {
  const [state, setState] = useState<{ url: string | null; data: T | null; error: string | null }>({ url: null, data: null, error: null });
  const [paused, setPaused] = useState(false);
  const soon = useRef(moving);
  const poke = useRef(() => {});
  useEffect(() => {
    soon.current = moving;
  });

  useEffect(() => {
    let active = true;
    let running = false;
    let again = false; // Asked for while a request was under way
    let timer: number | undefined;
    let latest: T | null = null;
    let lastUsed = Date.now();
    const used = () => { lastUsed = Date.now(); };

    async function load() {
      window.clearTimeout(timer);
      if (running) {
        again = true;
        return;
      }
      if (!active || document.hidden) return; // Coming back to the tab loads again
      if (Date.now() - lastUsed > IDLE_MS) {
        setPaused(true);
        return;
      }
      running = true;
      let failed = false;
      try {
        const data = (await request(url)) as T;
        latest = data;
        if (active) setState({ url, data, error: null });
      } catch (caught) {
        failed = true;
        const error = caught as Error & { status?: number };
        // Keep showing what we have if only a refresh fails, but not once it has been refused
        const refused = error.status === 401 || error.status === 403;
        if (active) setState((old) => ({ url, data: old.url === url && !refused ? old.data : null, error: error.message }));
      }
      running = false;
      if (!active) return;
      setPaused(false);
      if (again) {
        again = false;
        void load();
      } else {
        timer = window.setTimeout(() => void load(), !failed && latest && soon.current(latest) ? MOVING_MS : STILL_MS);
      }
    }

    poke.current = () => {
      used();
      void load();
    };
    const shown = () => (document.hidden ? window.clearTimeout(timer) : void load());
    INPUT.forEach((name) => window.addEventListener(name, used, { passive: true }));
    document.addEventListener('visibilitychange', shown);
    void load();
    return () => {
      active = false;
      window.clearTimeout(timer);
      INPUT.forEach((name) => window.removeEventListener(name, used));
      document.removeEventListener('visibilitychange', shown);
    };
  }, [url]);

  const woken = useRef(wake);
  useEffect(() => {
    if (woken.current === wake) return;
    woken.current = wake;
    poke.current();
  }, [wake]);

  const current = state.url === url;
  return { data: current ? state.data : null, error: current ? state.error : null, paused };
}
