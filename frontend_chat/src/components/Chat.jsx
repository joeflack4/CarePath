// The conversation: the question box and its answer, or a past conversation from the history.
import { useEffect, useState } from 'react';
import Answer from './Answer';
import PassOn from '../inbox/PassOn';
import SearchMenu from './SearchMenu';

// Names for the LLM modes. The server says which of them it allows.
const LLM_MODE_LABELS = {
  'mock': 'Mock (Testing)',
  'gguf': 'GGUF (Qwen 1.5B)',
  'qwen': 'Qwen (Transformers)',
  'Qwen3-4B-Thinking-2507': 'Qwen3 4B Thinking',
  'hosted': 'DeepSeek V4.1 Flash',
};

const modelName = (mode) => LLM_MODE_LABELS[mode] || mode;

// The menu's choices. The empty value leaves the model to the server.
const modelOptions = (modes) => [
  { value: '', text: modes.default ? `Server default (${modelName(modes.default)})` : 'Server default' },
  ...modes.allowed.map((value) => ({ value, text: modelName(value) })),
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
function Details({ conversationId, traceId, llmMode, inferenceMs, answer }) {
  const { refused, reason, provider, prompt_version: promptVersion } = answer || {};
  return (
    <details className="mt-4 pt-3 border-t border-gray-200 text-xs text-gray-500">
      <summary className="cursor-pointer font-medium">Details</summary>
      <div className="mt-2 space-y-1 break-words">
        <p><strong>Conversation ID:</strong> {conversationId}</p>
        <p><strong>Trace ID:</strong> {traceId}</p>
        <p><strong>LLM Mode:</strong> {llmMode}</p>
        {provider && <p><strong>Answered by:</strong> {provider}</p>}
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

function Exchange({ question, answer, notice, children }) {
  const text = withoutNotice(answer, notice);
  return (
    <div className="bg-white p-4 sm:p-6 rounded-lg border border-gray-200">
      <h3 className="text-sm font-medium text-gray-500 mb-1">Your question</h3>
      <p className="mb-4 whitespace-pre-wrap break-words" data-testid="asked">{question}</p>
      <h3 className="text-sm font-medium text-gray-500 mb-2">Response</h3>
      {notice && <div className={text ? 'mb-3' : ''}><Notice text={notice} /></div>}
      {text && <Answer text={text} />}
      {children}
    </div>
  );
}

export function PastConversation({ log, who, isAdmin }) {
  const [question, answer] = ['user', 'assistant'].map((role) => log.messages?.find((m) => m.role === role));
  return (
    <div className="space-y-2">
      <p className="text-sm text-gray-600">
        Past conversation{who && ` about ${who}`}, {new Date(log.started_at).toLocaleString()}
      </p>
      <Exchange question={question?.content || 'No message'} answer={answer?.content || 'No response'} notice={answer?.notice}>
        {isAdmin && (
          <Details conversationId={log.conversation_id} traceId={log.trace_id}
            llmMode={answer?.model_name} inferenceMs={answer?.latency_ms} answer={answer} />
        )}
      </Exchange>
    </div>
  );
}

export default function Chat({ chat, name, blockedBy, isAdmin, modes, mode, onModeChange, onDraft, onSend, onRetry, onPass }) {
  const { draft, asked, response, error, isLoading, startedAt, finishedAt } = chat;

  function handleSubmit(e) {
    e.preventDefault();
    if (blockedBy || isLoading || !draft.trim()) return;
    onSend(draft, isAdmin ? mode : null);
  }

  return (
    <div className="space-y-4">
      <form onSubmit={handleSubmit} className="space-y-3">
        <div>
          <label htmlFor="query" className="block text-sm font-medium text-gray-700 mb-1">
            Your Question
          </label>
          <textarea
            id="query"
            value={draft}
            onChange={(e) => onDraft(e.target.value)}
            placeholder={name ? `Ask a question about ${name}'s health records...` : 'Ask a question about your health records...'}
            rows={4}
            maxLength={2000}
            className="w-full p-4 bg-white border border-gray-300 rounded-lg focus:ring-2 focus:ring-blue-500 focus:border-blue-500 outline-none resize-none"
            disabled={isLoading}
          />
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

        {startedAt && !error && <Timer key={startedAt} startedAt={startedAt} finishedAt={finishedAt} />}
      </form>

      {error && (
        <div role="alert" className="bg-red-50 border border-red-200 text-red-700 px-4 py-3 rounded-lg break-words">
          <strong>Error:</strong> {error}
          <button type="button" className="ml-4 underline" onClick={onRetry}>Try again</button>
        </div>
      )}

      {response && (
        <Exchange question={asked} answer={response.response} notice={response.notice}>
          {isAdmin && (
            <Details conversationId={response.conversation_id} traceId={response.trace_id}
              llmMode={response.llm_mode} inferenceMs={response.inference_time_ms} answer={response} />
          )}
        </Exchange>
      )}

      {/* The routing may notice an emergency before the answer is there, or when the answer doesn't */}
      {chat.route?.notice && !response?.notice && <Notice text={chat.route.notice} />}
      {response && !response.refused && chat.route?.offer && <PassOn offer={chat.route.offer} state={chat.passed} onPass={onPass} />}
    </div>
  );
}
