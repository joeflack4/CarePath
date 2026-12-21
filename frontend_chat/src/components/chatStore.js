// Each patient's current conversation, kept by the Chat page. Every question gets a request number,
// and an answer is only shown if its number is still the current one.
import { useCallback, useRef, useState } from 'react';
import { submitChat } from '../services/api';

const EMPTY = {
  draft: '', asked: null, response: null, error: null, isLoading: false,
  startedAt: null, finishedAt: null, past: null, request: 0,
};

export default function useChats() {
  const [chats, setChats] = useState({});
  const [answered, setAnswered] = useState(0); // How many questions have finished, so the history knows to reload
  const requests = useRef(0);

  const read = useCallback((mrn) => chats[mrn] || EMPTY, [chats]);

  const update = useCallback((mrn, updates) => {
    setChats((old) => ({ ...old, [mrn]: { ...(old[mrn] || EMPTY), ...updates } }));
  }, []);

  /** Start over, with a question filled in if given. An answer still on its way is dropped. */
  const newChat = useCallback((mrn, draft = '') => {
    const request = ++requests.current;
    setChats((old) => ({ ...old, [mrn]: { ...EMPTY, draft, request } }));
  }, []);

  const send = useCallback(async (mrn, question, llmMode) => {
    const request = ++requests.current;
    update(mrn, {
      asked: question, response: null, error: null, past: null,
      isLoading: true, startedAt: Date.now(), finishedAt: null, request,
    });
    let result;
    try {
      result = { response: await submitChat(mrn, question, llmMode || null) };
    } catch (err) {
      result = { error: err.message };
    }
    setAnswered((count) => count + 1); // A dropped answer is in the history too
    setChats((old) => (old[mrn]?.request === request
      ? { ...old, [mrn]: { ...old[mrn], ...result, isLoading: false, finishedAt: Date.now() } }
      : old));
  }, [update]);

  return { read, update, newChat, send, answered };
}
