// Who is signed in, kept in step with the server and with this browser's other tabs.
import { useCallback, useEffect, useRef, useState } from 'react';
import { forgetOthersChat } from '../help/elements';
import { fetchMe, forgetSession, signIn, signOut, whenRefused } from './api';

const ENDED = 'Your session has ended. Please sign in again.';
const NOBODY = { signed_in: false };

/** One text per person, to tell when the page belongs to somebody else */
export const identity = (me) => (me.signed_in ? `${me.role}:${me.patient?.mrn ?? ''}` : '');

/**
 * `me` is null until the server has said who is signed in. `note` explains a return to the sign-in page,
 * and `failed` says that the server couldn't be asked.
 */
export default function useSession() {
  const [state, setState] = useState({ me: null, note: null, failed: false });
  const now = useRef(null); // The latest `me`, for answers that arrive later
  const tabs = useRef(null);

  const show = useCallback((me, note = null) => {
    now.current = me;
    forgetOthersChat(identity(me)); // Before the page is drawn, so the robot never starts with somebody else's chat
    setState({ me, note, failed: false });
  }, []);

  const check = useCallback(async () => {
    const before = now.current;
    try {
      const me = await fetchMe();
      if (now.current !== before) return; // Somebody signed in or out meanwhile
      if (before && identity(before) === identity(me)) return;
      if (before?.signed_in) forgetSession(); // Anything still on its way was for the person before
      show(me, before?.signed_in && !me.signed_in ? ENDED : null);
    } catch {
      if (!now.current) setState((old) => ({ ...old, failed: true }));
    }
  }, [show]);

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- it only sets state once the server has answered
    check();
    whenRefused((status) => {
      if (status === 403) check(); // Perhaps another tab has signed in as someone else
      else {
        forgetSession();
        show(NOBODY, ENDED);
      }
    });
    const onVisible = () => { if (!document.hidden) check(); };
    document.addEventListener('visibilitychange', onVisible);
    const channel = new BroadcastChannel('carepath_session');
    channel.onmessage = check;
    tabs.current = channel;
    return () => {
      whenRefused(() => {});
      document.removeEventListener('visibilitychange', onVisible);
      channel.close();
    };
  }, [check, show]);

  const enter = useCallback(async (who) => {
    show(await signIn(who));
    tabs.current.postMessage('changed');
  }, [show]);

  const leave = useCallback(async () => {
    await signOut();
    show(NOBODY);
    tabs.current.postMessage('changed');
  }, [show]);

  return { ...state, check, enter, leave };
}
