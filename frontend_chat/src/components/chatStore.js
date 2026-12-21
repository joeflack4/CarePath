// Each patient's current conversation. It lives outside the page, so it is still there after switching tabs.
// Every question gets a request number, and an answer is only shown if its number is still the current one.
import { useCallback, useSyncExternalStore } from 'react';
import { submitChat } from '../services/api';

const EMPTY = {
  draft: '', asked: null, response: null, error: null, isLoading: false,
  startedAt: null, finishedAt: null, past: null, request: 0,
};

const chats = new Map();
const listeners = new Set();
let requests = 0;
let answered = 0; // How many questions have finished, so the history knows to reload

const read = (key) => chats.get(key) || EMPTY;

function write(key, updates) {
  chats.set(key, { ...read(key), ...updates });
  listeners.forEach((listener) => listener());
}

function subscribe(listener) {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

export function useChat(key) {
  return useSyncExternalStore(subscribe, useCallback(() => read(key), [key]));
}

export function useAnswered() {
  return useSyncExternalStore(subscribe, () => answered);
}

export function updateChat(key, updates) {
  write(key, updates);
}

/** Start over, with a question filled in if given. An answer still on its way is dropped. */
export function newChat(key, draft = '') {
  write(key, { ...EMPTY, draft, request: ++requests });
}

export async function sendQuestion(key, mrn, question, llmMode) {
  const request = ++requests;
  write(key, {
    asked: question, response: null, error: null, past: null,
    isLoading: true, startedAt: Date.now(), finishedAt: null, request,
  });
  let result;
  try {
    result = { response: await submitChat(mrn, question, llmMode || null) };
  } catch (err) {
    result = { error: err.message };
  }
  answered += 1; // A dropped answer is in the history too
  const current = read(key).request === request;
  write(key, current ? { ...result, isLoading: false, finishedAt: Date.now() } : {});
}
