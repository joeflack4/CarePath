// The Chat tab: the assistant, with past conversations in a panel beside it (over it on a phone).
import { useEffect, useLayoutEffect, useRef, useState, useSyncExternalStore } from 'react';
import Chat, { PastConversation } from './Chat';
import ChatHistory from './ChatHistory';
import useChats from './chatStore';
import LimitNotice from '../limits/LimitNotice';
import { stopped } from '../limits/words';
import { fetchLlmModes } from '../services/api';

const button = 'px-3 py-1.5 text-sm font-medium border border-gray-300 rounded-lg bg-white text-gray-700 hover:bg-gray-50';

const NARROW = '(max-width: 767px)';
const watchWidth = (listener) => {
  const query = window.matchMedia(NARROW);
  query.addEventListener('change', listener);
  return () => query.removeEventListener('change', listener);
};
const isNarrow = () => window.matchMedia(NARROW).matches;

// A side panel on a wide screen. On a phone it is a modal dialog, which keeps the keyboard inside it.
function Panel({ narrow, onClose, children }) {
  const dialog = useRef(null);

  // Closing it while it's still on the page gives the keyboard back to the History button
  useLayoutEffect(() => {
    const element = dialog.current;
    if (!element) return undefined;
    element.showModal();
    return () => element.close();
  }, [narrow]);

  const content = (
    <>
      <div className="flex items-center justify-between mb-3">
        <h2 className="text-lg font-semibold">History</h2>
        <button type="button" className={button} onClick={onClose}>Close</button>
      </div>
      {children}
    </>
  );

  return narrow ? (
    <dialog ref={dialog} aria-label="Chat history" onCancel={(e) => { e.preventDefault(); onClose(); }}
      className="fixed inset-0 m-0 w-full h-full max-w-none max-h-none overflow-y-auto bg-gray-50 p-4">
      {content}
    </dialog>
  ) : (
    <aside aria-label="Chat history" className="w-72 lg:w-80 shrink-0">{content}</aside>
  );
}

export default function ChatPage({ role, patient, patients = [], ask, onAskDone }) {
  const isAdmin = role === 'admin';
  const mrn = patient?.mrn || null;
  const { read, update, newChat, send, pass, answered, limit } = useChats();
  const chat = read(mrn);
  const narrow = useSyncExternalStore(watchWidth, isNarrow);
  const [showHistory, setShowHistory] = useState(false);
  const [everyone, setEveryone] = useState(false);
  const [modes, setModes] = useState({ default: '', allowed: [] });
  const [mode, setMode] = useState(''); // Empty means the server's default
  const historyButton = useRef(null);

  useEffect(() => {
    if (!isAdmin) return;
    fetchLlmModes()
      .then(setModes)
      .catch(() => {}); // "Server default" still works
  }, [isAdmin]);

  // "Ask about this" elsewhere: fill the question in, without sending it
  useEffect(() => {
    if (!ask) return;
    newChat(ask.mrn, ask.question);
    onAskDone?.();
  }, [ask, newChat, onAskDone]);

  useEffect(() => {
    const close = () => { if (!window.location.hash.startsWith('#chat')) setShowHistory(false); };
    window.addEventListener('hashchange', close);
    return () => window.removeEventListener('hashchange', close);
  }, []);

  const nameOf = (number) => patients.find((p) => p.mrn === number)?.name
    || (number === mrn && patient?.name) || number;
  const showEveryone = isAdmin && (everyone || !mrn);

  function closeHistory() {
    setShowHistory(false);
    historyButton.current?.focus();
  }

  function open(log) {
    update(mrn, { past: log });
    if (narrow) closeHistory();
  }

  return (
    <div className="flex items-start gap-6">
      <div className="flex-1 min-w-0 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-lg font-semibold">
            {isAdmin ? (mrn ? `Ask about ${patient.name || mrn}` : 'Chat') : 'Ask about your health'}
          </h2>
          <div className="flex gap-2">
            {(chat.asked || chat.past || chat.draft) && (
              <button type="button" className={button} onClick={() => newChat(mrn)}>New chat</button>
            )}
            <button type="button" ref={historyButton} className={button} aria-expanded={showHistory}
              onClick={() => setShowHistory((shown) => !shown)}>History</button>
          </div>
        </div>

        <LimitNotice id="chat-limit" limit={limit} />

        {chat.past ? (
          <PastConversation log={chat.past} isAdmin={isAdmin}
            who={isAdmin ? nameOf(chat.past.patient_mrn) : null} />
        ) : mrn ? (
          <Chat chat={chat} name={isAdmin ? patient?.name || mrn : null}
            blockedBy={stopped(limit) ? 'chat-limit' : null}
            onDraft={(draft) => update(mrn, { draft })} onSend={(question, llmMode) => send(mrn, question, llmMode, !isAdmin)}
            onPass={() => pass(mrn, chat)}
            onRetry={() => newChat(mrn, chat.asked)} isAdmin={isAdmin}
            modes={modes} mode={mode} onModeChange={setMode} />
        ) : (
          <p className="text-sm text-gray-600">Choose a patient at the top to ask a question.</p>
        )}
      </div>

      {showHistory && (
        <Panel narrow={narrow} onClose={closeHistory}>
          {isAdmin && mrn && (
            <div className="flex gap-4 mb-3 text-sm" role="radiogroup" aria-label="Whose history">
              {[[false, 'This patient'], [true, 'Everyone']].map(([value, label]) => (
                <label key={label} className="flex items-center gap-1.5">
                  <input type="radio" name="history-scope" checked={everyone === value}
                    onChange={() => setEveryone(value)} />
                  {label}
                </label>
              ))}
            </div>
          )}
          <ChatHistory patientMrn={showEveryone ? null : mrn} version={answered}
            nameOf={showEveryone ? nameOf : null} openId={chat.past?.conversation_id} onOpen={open} />
        </Panel>
      )}
    </div>
  );
}
