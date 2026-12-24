// Each patient's current conversation, kept by the Chat page. Every question gets a request number,
// and an answer is only shown if its number is still the current one.
import { useCallback, useRef, useState } from 'react';
import { passOn, routeQuestion } from '../inbox/api';
import useLimit from '../limits/useLimit';
import { fetchChatLog, fetchChatLogs, submitChat } from '../services/api';
import { summarizedIn, turnFromResponse, turnsFromLog } from './conversation';

const EMPTY = {
  draft: '', turns: [], // The conversation so far, oldest first. See conversation.js
  conversationId: null, turnsLeft: null, // Null until the server has said it
  summarized: 0, // How many of the oldest questions the assistant gets only as a summary
  opened: null, // The saved conversation this was opened from
  pending: null, error: null, isLoading: false, // `pending` is the question on its way. `error` is {message, over}
  startedAt: null, finishedAt: null, request: 0,
  route: null, passed: null, // Whether this question can be passed on to the clinic, and whether it was
};

const RECENT_MS = 3 * 60_000;

/**
 * The saved conversation that has the answer to a question whose reply never arrived, or undefined.
 * Without it, asking again would count and pay for the question twice.
 */
async function findSaved(mrn, question, { conversationId, asked, askedBy, startedAt }) {
  if (conversationId) {
    const log = await fetchChatLog(conversationId);
    return turnsFromLog(log).slice(asked).some((turn) => turn.question === question) ? log : undefined;
  }
  const { items } = await fetchChatLogs({ patientMrn: mrn, limit: 10 });
  const saved = items.find((log) => log.asked_by === askedBy && log.messages[0]?.content === question
    && new Date(log.started_at).getTime() > startedAt - RECENT_MS); // Clocks differ, and it may be asked often
  return saved && fetchChatLog(saved.conversation_id);
}

const fromSaved = (log) => ({
  turns: turnsFromLog(log), conversationId: log.conversation_id, turnsLeft: log.turns_left ?? null, summarized: summarizedIn(log),
});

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

  /** Show a conversation from the history, to read or to go on with. An answer still on its way is dropped. */
  const open = useCallback((mrn, log) => {
    const request = ++requests.current;
    setChats((old) => ({
      ...old,
      [mrn]: { ...EMPTY, turns: turnsFromLog(log), conversationId: log.conversation_id, turnsLeft: log.turns_left, summarized: summarizedIn(log), opened: log, request },
    }));
  }, []);

  // Only for the answer it was asked about
  const patch = useCallback((mrn, request, updates) => {
    setChats((old) => (old[mrn]?.request === request ? { ...old, [mrn]: { ...old[mrn], ...updates } } : old));
  }, []);

  /** `offer`: also ask whether the question can be passed on, or may be an emergency. For patients */
  const send = useCallback(async (mrn, question, llmMode, offer = false) => {
    const { conversationId, turns } = read(mrn);
    const request = ++requests.current;
    const startedAt = Date.now();
    update(mrn, {
      draft: '', pending: question, error: null,
      isLoading: true, startedAt, finishedAt: null, request, route: null, passed: null,
    });
    // Asked beside the question and never waited for. A failure shows nothing: the answer is what was asked for
    if (offer) routeQuestion(question).then((route) => patch(mrn, request, { route })).catch(() => {});
    const showLimit = track();
    const sentAt = performance.now();
    let result;
    try {
      const response = await submitChat(mrn, question, llmMode || null, conversationId);
      result = {
        turns: [...turns, turnFromResponse(question, response)],
        conversationId: response.conversation_id || conversationId,
        turnsLeft: response.turns_left ?? null,
        summarized: response.summarized || 0,
      };
      showLimit(response.usage, sentAt); // Counted when it arrived, not when the answer was ready
      // Another browser tab asked something in between, and the assistant knows of it. So show it here too
      if (response.turn > result.turns.length) {
        fetchChatLog(response.conversation_id)
          .then((log) => patch(mrn, request, { turns: turnsFromLog(log), turnsLeft: log.turns_left })).catch(() => {});
      }
    } catch (err) {
      const saved = err.status === 0 && await findSaved(mrn, question, {
        conversationId, asked: turns.length, askedBy: offer ? 'patient' : 'admin', startedAt,
      }).catch(() => undefined);
      if (saved) {
        result = fromSaved(saved);
        refresh();
      } else if (err.usage) {
        showLimit(err.usage);
        result = { startedAt: null, draft: question }; // The notice says why. What was typed is back in the box
      } else {
        // `over`: this conversation can't go on, because it's gone or full
        result = { draft: question, error: { message: err.message, over: !!conversationId && [404, 409].includes(err.status) } };
        refresh(); // It may have been counted before it failed
      }
    }
    setAnswered((count) => count + 1); // A dropped answer is in the history too
    setChats((old) => (old[mrn]?.request === request
      ? { ...old, [mrn]: { ...old[mrn], ...result, pending: null, isLoading: false, finishedAt: Date.now() } }
      : old));
  }, [read, update, patch, track, refresh]);

  const pass = useCallback(async (mrn, { request, route }) => {
    patch(mrn, request, { passed: 'sending' });
    try {
      await passOn(route.to === 'clinic' ? 'clinic' : 'person', route.test);
      patch(mrn, request, { passed: 'done' });
    } catch {
      patch(mrn, request, { passed: 'failed' });
    }
  }, [patch]);

  return { read, update, newChat, open, send, pass, answered, limit };
}
