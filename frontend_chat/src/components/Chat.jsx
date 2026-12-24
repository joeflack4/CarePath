// A conversation: its questions and answers, and the box for the next question below them.
import { useEffect, useRef, useState } from 'react';
import Answer from './Answer';
import PassOn from '../inbox/PassOn';
import SearchMenu from './SearchMenu';

// Names for the LLM modes. The server says which of them it allows.
const LLM_MODE_LABELS = {
  'mock': 'Mock (Testing)',
  'gguf': 'GGUF (Qwen 1.5B)',
  'qwen': 'Qwen (Transformers)',
  'Qwen3-4B-Thinking-2507': 'Qwen3 4B Thinking',
  'hosted': 'Hosted model',
};

// "maker/Some-Model-1B" as "Some Model 1B"
const readable = (model) => model.split('/').at(-1).replaceAll('-', ' ');

// The server says which model the hosted one is now
const modelName = (mode, hosted) => (mode === 'hosted' && hosted ? readable(hosted) : LLM_MODE_LABELS[mode] || mode);

// The menu's choices. The empty value leaves the model to the server.
const modelOptions = (modes) => [
  { value: '', text: modes.default ? `Server default (${modelName(modes.default, modes.hosted_model)})` : 'Server default' },
  ...modes.allowed.map((value) => ({ value, text: modelName(value, modes.hosted_model) })),
];

// Milliseconds as "1m 5s"
function formatDuration(ms) {
  const seconds = Math.floor(ms / 1000);
  return seconds < 60 ? `${seconds}s` : `${Math.floor(seconds / 60)}m ${seconds % 60}s`;
}

// Counts up while waiting, then shows how long it took
function Timer({ startedAt, finishedAt }) {
  const [now, setNow] = useState(() => Date.now());

  useEffect(() => {
    if (finishedAt) return undefined;
    const timer = setInterval(() => setNow(Date.now()), 100);
    return () => clearInterval(timer);
  }, [finishedAt]);

  return (
    <p className="text-sm text-gray-600">
      <span className="font-medium">{finishedAt ? 'Total time:' : 'Elapsed time:'}</span>{' '}
      {formatDuration(Math.max(0, (finishedAt || now) - startedAt))}
    </p>
  );
}

// Technical ids, for the admin only
function Details({ conversationId, turn }) {
  const { refused, reason, provider, model, promptVersion, traceId, llmMode, inferenceMs } = turn;
  return (
    <details className="mt-4 pt-3 border-t border-gray-200 text-xs text-gray-500">
      <summary className="cursor-pointer font-medium">Details</summary>
      <div className="mt-2 space-y-1 break-words">
        <p><strong>Conversation ID:</strong> {conversationId}</p>
        <p><strong>Trace ID:</strong> {traceId}</p>
        <p><strong>LLM Mode:</strong> {llmMode}</p>
        {provider && <p><strong>Answered by:</strong> {model ? `${readable(model)} at ${provider}` : provider}</p>}
        {promptVersion && <p><strong>Prompt version:</strong> {promptVersion}</p>}
        {reason && <p><strong>{refused ? 'Refused' : 'Emergency notice'}:</strong> {reason}</p>}
        {inferenceMs ? <p><strong>Inference Time:</strong> {formatDuration(inferenceMs)}</p> : null}
      </div>
    </details>
  );
}

// What to do in a possible emergency. Always the same words, from the server
function Notice({ text }) {
  return <p role="alert" className="rounded-lg border-2 border-red-600 bg-red-50 px-4 py-3 font-medium text-red-900">{text}</p>;
}

// An answer to a possible emergency starts with the notice, which is shown as a box instead
const withoutNotice = (text, notice) => (notice && text.startsWith(notice) ? text.slice(notice.length).trim() : text);

function Asked({ text }) {
  return (
    <div className="ml-auto w-fit max-w-[85%] rounded-lg border border-blue-200 bg-blue-50 px-4 py-3">
      <h3 className="sr-only">Your question</h3>
      <p className="whitespace-pre-wrap break-words" data-testid="asked">{text}</p>
    </div>
  );
}

function Turn({ turn, conversationId, isAdmin }) {
  const text = withoutNotice(turn.text, turn.notice);
  return (
    <>
      <Asked text={turn.question} />
      <div className="bg-white p-4 sm:p-6 rounded-lg border border-gray-200">
        <h3 className="sr-only">Response</h3>
        {turn.notice && <div className={text ? 'mb-3' : ''}><Notice text={turn.notice} /></div>}
        {text && <Answer text={text} />}
        {turn.notKept && (
          <p className="mt-3 text-sm text-amber-800">This answer couldn&apos;t be saved, so the assistant won&apos;t remember it.</p>
        )}
        {isAdmin && <Details conversationId={conversationId} turn={turn} />}
      </div>
    </>
  );
}

// Between the last message that the assistant gets as a summary and the first that it gets word for word
function Summarized() {
  return (
    <p className="flex items-center gap-3 pt-3 text-center text-sm text-gray-600 before:h-px before:flex-1 before:bg-gray-300 after:h-px after:flex-1 after:bg-gray-300">
      <span className="max-w-[75%] text-balance">Earlier messages are summarized for the AI</span>
    </p>
  );
}

/** Every question and answer so far, and the question that is on its way */
export function Thread({ chat, isAdmin }) {
  const { turns, summarized, pending, conversationId, error, startedAt, finishedAt } = chat;
  const last = useRef(null);

  // Bring a new question, and then its answer, into view
  useEffect(() => {
    if (startedAt) last.current?.scrollIntoView({ block: 'nearest' });
  }, [startedAt, finishedAt]);

  if (!turns.length && !pending) return null;
  return (
    <div className="space-y-4">
      <ol role="log" aria-label="Conversation" className="space-y-6">
        {turns.map((turn, i) => (
          <li key={i} ref={!pending && i === turns.length - 1 ? last : null} className="space-y-3">
            <Turn turn={turn} conversationId={conversationId} isAdmin={isAdmin} />
            {i === summarized - 1 && <Summarized />}
          </li>
        ))}
        {pending && <li ref={last}><Asked text={pending} /></li>}
      </ol>
      {startedAt && !error && <Timer key={startedAt} startedAt={startedAt} finishedAt={finishedAt} />}
    </div>
  );
}

const FEW_LEFT = 3;

export default function Chat({ chat, name, blockedBy, isAdmin, modes, mode, onModeChange, onDraft, onSend, onNewChat, onPass }) {
  const { draft, turns, turnsLeft, error, isLoading } = chat;
  const last = isLoading || error ? null : turns.at(-1); // The answer to the question that `chat.route` is about

  function submit() {
    if (blockedBy || isLoading || !draft.trim()) return;
    onSend(draft, isAdmin ? mode : null);
  }

  const about = name ? `about ${name}'s health records` : 'about your health records';
  return (
    <div className="space-y-4">
      <Thread chat={chat} isAdmin={isAdmin} />

      {/* The routing may notice an emergency before the answer is there, or when the answer doesn't */}
      {chat.route?.notice && !last?.notice && <Notice text={chat.route.notice} />}
      {last && !last.refused && chat.route?.offer && <PassOn offer={chat.route.offer} state={chat.passed} onPass={onPass} />}

      {error && (
        <div role="alert" className="bg-red-50 border border-red-200 text-red-700 px-4 py-3 rounded-lg break-words">
          <strong>Error:</strong> {error.message}
          {error.over ? (
            <button type="button" className="ml-4 underline" onClick={() => onNewChat(draft)}>Ask in a new chat</button>
          ) : (
            <button type="button" className="ml-4 underline" disabled={!!blockedBy} onClick={submit}>Try again</button>
          )}
        </div>
      )}

      <form onSubmit={(e) => { e.preventDefault(); submit(); }} className="space-y-3">
        <div>
          <label htmlFor="query" className="block text-sm font-medium text-gray-700 mb-1">
            Your Question
          </label>
          <textarea
            id="query"
            value={draft}
            onChange={(e) => onDraft(e.target.value)}
            placeholder={turns.length ? 'Ask a follow-up question...' : `Ask a question ${about}...`}
            rows={turns.length ? 3 : 4}
            maxLength={2000}
            className="w-full p-4 bg-white border border-gray-300 rounded-lg focus:ring-2 focus:ring-blue-500 focus:border-blue-500 outline-none resize-none read-only:bg-gray-100"
            readOnly={isLoading} // Unlike "disabled", this keeps the keyboard in the box
          />
          {turnsLeft > 0 && turnsLeft <= FEW_LEFT && (
            <p className="mt-1 text-sm text-gray-700">
              {turnsLeft === 1 ? 'You can ask 1 more question' : `You can ask ${turnsLeft} more questions`} in this chat.
            </p>
          )}
          <p className="mt-1 text-xs text-gray-500">
            Don&apos;t enter real personal or health information.{' '}
            {isAdmin
              ? 'Anyone using this demo as the admin can see your questions.'
              : 'Anyone using this demo as the same patient, or as the admin, can see your questions.'}
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-4">
          <button
            type="submit"
            disabled={!!blockedBy || isLoading || !draft.trim()}
            aria-describedby={blockedBy || undefined}
            className="bg-blue-600 hover:bg-blue-700 text-white px-6 py-2 rounded-lg font-medium transition-colors disabled:opacity-50 disabled:cursor-not-allowed flex items-center"
          >
            {isLoading && (
              <span className="animate-spin rounded-full h-4 w-4 border-b-2 border-white mr-2"></span>
            )}
            {isLoading ? 'Submitting...' : 'Submit'}
          </button>
          {isAdmin && (
            <div className="flex max-w-full flex-wrap items-center gap-2 text-sm text-gray-700">
              <span aria-hidden="true">LLM Mode</span>
              <SearchMenu
                label="LLM Mode"
                searchLabel="Search models"
                noMatch="No model matches."
                options={modelOptions(modes)}
                value={mode}
                onChoose={onModeChange}
                disabled={isLoading}
                className="max-w-full"
                panelClassName="left-0 w-88"
              />
            </div>
          )}
        </div>
      </form>
    </div>
  );
}
