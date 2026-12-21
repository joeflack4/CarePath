// Loads an address and keeps it fresh while someone is looking at the page.
import { useCallback, useEffect, useState } from 'react';
import { request } from './api';

const REFRESH_MS = 3000;
const IDLE_MS = 10 * 60 * 1000; // An open tab nobody uses shouldn't keep the server awake

export default function useLive(url) {
  const [state, setState] = useState({ url: null, data: null, error: null });
  const [paused, setPaused] = useState(false);
  const [round, setRound] = useState(0);

  useEffect(() => {
    let active = true;
    let lastUsed = Date.now();
    const used = () => { lastUsed = Date.now(); };

    async function load() {
      try {
        const data = await request(url);
        if (active) setState({ url, data, error: null });
      } catch (error) {
        // Keep showing what we have if only a refresh fails, but not once it has been refused
        const refused = error.status === 401 || error.status === 403;
        if (active) setState((old) => ({ url, data: old.url === url && !refused ? old.data : null, error: error.message }));
      }
    }

    load();
    const timer = setInterval(() => {
      if (document.hidden) return;
      if (Date.now() - lastUsed > IDLE_MS) {
        clearInterval(timer);
        setPaused(true);
        return;
      }
      load();
    }, REFRESH_MS);
    window.addEventListener('pointermove', used);
    window.addEventListener('keydown', used);
    return () => {
      active = false;
      clearInterval(timer);
      window.removeEventListener('pointermove', used);
      window.removeEventListener('keydown', used);
    };
  }, [url, round]);

  const resume = useCallback(() => {
    setPaused(false);
    setRound((n) => n + 1);
  }, []);
  const current = state.url === url;
  return { data: current ? state.data : null, error: current ? state.error : null, paused, resume };
}
