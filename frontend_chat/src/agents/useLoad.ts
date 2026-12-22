// Loads something from the server, and keeps asking while it can still change.
import { useCallback, useEffect, useRef, useState } from 'react';

interface State<T> {
  key: string | null;
  data: T | null;
  error: (Error & { status?: number }) | null;
}

const EVERY_MS = 1000;
const GIVE_UP_MS = 3 * 60 * 1000; // A case takes seconds. Don't ask for ever if one is lost

/**
 * @param key - Names what is loaded. A new key loads again
 * @param again - Ask again a second after an answer? Given the latest answer
 */
export default function useLoad<T>(key: string, load: () => Promise<T>, again?: (data: T | null) => boolean) {
  const [state, setState] = useState<State<T>>({ key: null, data: null, error: null });
  const [round, setRound] = useState(0);
  const [stalled, setStalled] = useState(false);
  // The functions are new on every render, so read the latest ones without starting over
  const latest = useRef({ load, again });
  useEffect(() => {
    latest.current = { load, again };
  });

  useEffect(() => {
    let active = true;
    let timer: number | undefined;
    let data: T | null = null;
    const started = Date.now();

    function next() {
      if (!latest.current.again?.(data)) return;
      if (Date.now() - started > GIVE_UP_MS) {
        setStalled(true);
        return;
      }
      timer = window.setTimeout(() => (document.hidden ? next() : void ask()), EVERY_MS);
    }

    async function ask() {
      try {
        data = await latest.current.load();
        if (!active) return;
        setState({ key, data, error: null });
      } catch (caught) {
        if (!active) return;
        const error = caught as Error & { status?: number };
        setState((old) => ({ key, data: old.key === key ? old.data : null, error }));
        if (error.status && error.status < 500) return; // Refused or gone: asking again won't help
      }
      next();
    }

    void ask();
    return () => {
      active = false;
      window.clearTimeout(timer);
    };
  }, [key, round]);

  const reload = useCallback(() => {
    setStalled(false);
    setRound((n) => n + 1);
  }, []);
  const current = state.key === key;
  return { data: current ? state.data : null, error: current ? state.error : null, stalled, reload };
}
