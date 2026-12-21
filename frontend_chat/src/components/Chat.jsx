// Chat Component
import { useState, useEffect, useRef } from 'react';
import Markdown from 'react-markdown';
import { fetchLlmModes, submitChat } from '../services/api';

// Names for the LLM modes. The server says which of them it allows.
const LLM_MODE_LABELS = {
  'mock': 'Mock (Testing)',
  'gguf': 'GGUF (Qwen 1.5B)',
  'qwen': 'Qwen (Transformers)',
  'Qwen3-4B-Thinking-2507': 'Qwen3 4B Thinking',
  'hf-qwen2.5': 'Qwen3 30B (Hosted)',
};

// Styles for model answers. Tailwind strips the browser defaults, so each element gets its own.
// Raw HTML in an answer is ignored by react-markdown, and images are not shown.
const ANSWER_COMPONENTS = {
  p: (props) => <p className="mb-3 last:mb-0" {...props} />,
  ul: (props) => <ul className="list-disc pl-6 mb-3 space-y-1" {...props} />,
  ol: (props) => <ol className="list-decimal pl-6 mb-3 space-y-1" {...props} />,
  h1: (props) => <h4 className="text-lg font-semibold mt-4 mb-2" {...props} />,
  h2: (props) => <h4 className="text-base font-semibold mt-4 mb-2" {...props} />,
  h3: (props) => <h5 className="text-sm font-semibold mt-3 mb-1" {...props} />,
  h4: (props) => <h5 className="text-sm font-semibold mt-3 mb-1" {...props} />,
  h5: (props) => <h5 className="text-sm font-semibold mt-3 mb-1" {...props} />,
  h6: (props) => <h5 className="text-sm font-semibold mt-3 mb-1" {...props} />,
  a: (props) => <a {...props} className="text-blue-600 underline" target="_blank" rel="noopener noreferrer" />,
  code: (props) => <code className="bg-gray-200 rounded px-1 text-sm break-words" {...props} />,
  pre: (props) => <pre className="bg-gray-200 rounded p-3 mb-3 overflow-x-auto text-sm" {...props} />,
  blockquote: (props) => <blockquote className="border-l-4 border-gray-300 pl-3 mb-3 text-gray-700" {...props} />,
  img: () => null,
};

export default function Chat({ chatState, onStateChange }) {
  const { query, patientMrn, llmMode, response, isLoading, error, fromRecord } = chatState;
  const [elapsedTime, setElapsedTime] = useState(0);
  const [allowedModes, setAllowedModes] = useState([]);
  const timerRef = useRef(null);

  useEffect(() => {
    fetchLlmModes()
      .then(({ allowed }) => setAllowedModes(allowed))
      .catch(() => {}); // "Server Default" still works
  }, []);

  // Timer effect - counts up while loading
  useEffect(() => {
    if (isLoading) {
      timerRef.current = setInterval(() => {
        setElapsedTime(prev => prev + 100); // Update every 100ms
      }, 100);
    } else {
      if (timerRef.current) {
        clearInterval(timerRef.current);
        timerRef.current = null;
      }
    }

    return () => {
      if (timerRef.current) {
        clearInterval(timerRef.current);
      }
    };
  }, [isLoading]);

  // Format milliseconds to human-readable time
  function formatTime(ms) {
    const totalSeconds = Math.floor(ms / 1000);
    const minutes = Math.floor(totalSeconds / 60);
    const seconds = totalSeconds % 60;

    if (minutes > 0) {
      return `${minutes}m ${seconds}s`;
    }
    return `${seconds}s`;
  }

  async function handleSubmit(e) {
    e.preventDefault();
    if (!query.trim() || !patientMrn.trim()) return;

    setElapsedTime(0);
    onStateChange({ isLoading: true, error: null });

    try {
      // Pass llmMode to API (null or empty string means use server default)
      const result = await submitChat(patientMrn, query, llmMode || null);
      onStateChange({ response: result, isLoading: false });
    } catch (err) {
      onStateChange({ error: err.message, isLoading: false });
    }
  }

  function handleNewChat() {
    setElapsedTime(0);
    onStateChange({
      query: '',
      patientMrn: 'P000123',
      llmMode: '',
      response: null,
      isLoading: false,
      error: null,
      fromRecord: false,
    });
  }

  return (
    <div className="space-y-6">
      {fromRecord && (
        <a href={`#patient/${encodeURIComponent(patientMrn)}`} className="text-sm font-medium text-blue-700 hover:underline">
          &larr; Back to the patient record
        </a>
      )}
      <form onSubmit={handleSubmit} className="space-y-4">
        {/* Patient MRN Input */}
        <div>
          <label htmlFor="patientMrn" className="block text-sm font-medium text-gray-700 mb-1">
            Patient MRN
          </label>
          <input
            type="text"
            id="patientMrn"
            value={patientMrn}
            onChange={(e) => onStateChange({ patientMrn: e.target.value })}
            placeholder="e.g., P000123"
            className="w-full max-w-xs px-4 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-blue-500 focus:border-blue-500 outline-none"
            disabled={isLoading}
          />
          <p className="mt-1 text-xs text-gray-500">Demo MRNs: P000123, or MRN1001 to MRN1005 for the children</p>
        </div>

        {/* LLM Mode Dropdown */}
        <div>
          <label htmlFor="llmMode" className="block text-sm font-medium text-gray-700 mb-1">
            LLM Mode
          </label>
          <select
            id="llmMode"
            value={llmMode || ''}
            onChange={(e) => onStateChange({ llmMode: e.target.value })}
            className="w-full max-w-xs px-4 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-blue-500 focus:border-blue-500 outline-none bg-white"
            disabled={isLoading}
          >
            <option value="">Server Default</option>
            {allowedModes.map((mode) => (
              <option key={mode} value={mode}>
                {LLM_MODE_LABELS[mode] || mode}
              </option>
            ))}
          </select>
          <p className="mt-1 text-xs text-gray-500">Select the AI model to use (default uses server configuration)</p>
        </div>

        {/* Query Input */}
        <div>
          <label htmlFor="query" className="block text-sm font-medium text-gray-700 mb-1">
            Your Question
          </label>
          <textarea
            id="query"
            value={query}
            onChange={(e) => onStateChange({ query: e.target.value })}
            placeholder="Ask a question about your health records..."
            rows={4}
            maxLength={2000}
            className="w-full p-4 border border-gray-300 rounded-lg focus:ring-2 focus:ring-blue-500 focus:border-blue-500 outline-none resize-none"
            disabled={isLoading}
          />
          <p className="mt-1 text-xs text-gray-500">
            Don&apos;t enter real personal or health information. Other visitors can see questions in Chat History.
          </p>
        </div>

        {/* Submit Button */}
        <div className="flex items-center space-x-4">
          <button
            type="submit"
            disabled={isLoading || !query.trim() || !patientMrn.trim()}
            className="bg-blue-600 hover:bg-blue-700 text-white px-6 py-2 rounded-lg font-medium transition-colors disabled:opacity-50 disabled:cursor-not-allowed flex items-center"
          >
            {isLoading && (
              <span className="animate-spin rounded-full h-4 w-4 border-b-2 border-white mr-2"></span>
            )}
            {isLoading ? 'Submitting...' : 'Submit'}
          </button>

          {response && (
            <button
              type="button"
              onClick={handleNewChat}
              className="border border-gray-300 hover:bg-gray-50 text-gray-700 px-6 py-2 rounded-lg font-medium transition-colors"
            >
              New Chat
            </button>
          )}
        </div>

        {/* Timer - shows while loading and after completion */}
        {(isLoading || (response && elapsedTime > 0)) && (
          <div className="text-sm text-gray-600">
            <span className="font-medium">{isLoading ? 'Elapsed time:' : 'Total time:'}</span> {formatTime(elapsedTime)}
          </div>
        )}
      </form>

      {/* Error Display */}
      {error && (
        <div className="bg-red-50 border border-red-200 text-red-700 px-4 py-3 rounded-lg">
          <strong>Error:</strong> {error}
        </div>
      )}

      {/* Response Display */}
      {response && (
        <div className="bg-gray-50 p-6 rounded-lg border border-gray-200">
          <h3 className="text-sm font-medium text-gray-500 mb-2">Response</h3>
          <div className="text-gray-900 break-words" data-testid="answer">
            <Markdown components={ANSWER_COMPONENTS}>{response.response}</Markdown>
          </div>

          <div className="mt-4 pt-4 border-t border-gray-200 text-xs text-gray-500 space-y-1">
            <p className="break-words"><strong>Conversation ID:</strong> {response.conversation_id}</p>
            <p className="break-words"><strong>Trace ID:</strong> {response.trace_id}</p>
            <p><strong>LLM Mode:</strong> {response.llm_mode}</p>
            {response.inference_time_ms && (
              <p><strong>Inference Time:</strong> {formatTime(response.inference_time_ms)}</p>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
