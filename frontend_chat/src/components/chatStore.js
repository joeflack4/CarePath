// Each patient's current conversation, kept by the Chat page. Every question gets a request number,
// and an answer is only shown if its number is still the current one.
import { useCallback, useRef, useState } from 'react';
import { passOn, routeQuestion } from '../inbox/api';
import useLimit from '../limits/useLimit';
import { submitChat } from '../services/api';

const EMPTY = {
  draft: '', asked: null, response: null, error: null, isLoading: false,
  startedAt: null, finishedAt: null, past: null, request: 0,
  route: null, passed: null, // Whether this question can be passed on to the clinic, and whether it was
};

export default function useChats() {
  const [chats, setChats] = useState({});
  const [answered, setAnswered] = useState(0); // How many questions have finished, so the history knows to reload
  const requests = useRef(0);
  const { limit, track, refresh } = useLimit();

  const read = useCallback((mrn) => chats[mrn] || EMPTY, [chats]);

  const update = useCallback((mrn, updates) => {
    setChats((old) => ({ ...old, [mrn]: { ...(old[mrn] || EMPTY), ...updates } }));
  }, []);

  /** Start over, with a question filled in if given. An answer still on its way is dropped. */
  const newChat = useCallback((mrn, draft = '') => {
    const request = ++requests.current;
    setChats((old) => ({ ...old, [mrn]: { ...EMPTY, draft, request } }));
  }, []);

  // Only for the answer it was asked about
  const patch = useCallback((mrn, request, updates) => {
    setChats((old) => (old[mrn]?.request === request ? { ...old, [mrn]: { ...old[mrn], ...updates } } : old));
  }, []);

  /** `offer`: also ask whether the question can be passed on, or may be an emergency. For patients */
  const send = useCallback(async (mrn, question, llmMode, offer = false) => {
    const request = ++requests.current;
    update(mrn, {
      asked: question, response: null, error: null, past: null,
      isLoading: true, startedAt: Date.now(), finishedAt: null, request, route: null, passed: null,
    });
    // Asked beside the question and never waited for. A failure shows nothing: the answer is what was asked for
    if (offer) routeQuestion(question).then((route) => patch(mrn, request, { route })).catch(() => {});
    const showLimit = track();
    const sentAt = performance.now();
    let result;
    try {
      result = { response: await submitChat(mrn, question, llmMode || null) };
      showLimit(result.response.usage, sentAt); // Counted when it arrived, not when the answer was ready
    } catch (err) {
      if (err.usage) {
        showLimit(err.usage);
        result = { startedAt: null }; // The notice says why. What was typed is still in the box
      } else {
        result = { error: err.message };
        refresh(); // It may have been counted before it failed
      }
    }
    setAnswered((count) => count + 1); // A dropped answer is in the history too
    setChats((old) => (old[mrn]?.request === request
      ? { ...old, [mrn]: { ...old[mrn], ...result, isLoading: false, finishedAt: Date.now() } }
      : old));
  }, [update, patch, track, refresh]);

  const pass = useCallback(async (mrn, { request, route }) => {
    patch(mrn, request, { passed: 'sending' });
    try {
      await passOn(route.to === 'clinic' ? 'clinic' : 'person', route.test);
      patch(mrn, request, { passed: 'done' });
    } catch {
      patch(mrn, request, { passed: 'failed' });
    }
  }, [patch]);

  return { read, update, newChat, send, pass, answered, limit };
}
