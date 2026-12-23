// Past conversations, one line for each, the last used first. The server limits a patient to their own.
import { useEffect, useState } from 'react';
import { fetchChatLogs } from '../services/api';

const PAGE_SIZE = 10;
const pageButton = 'px-3 py-1 text-sm border border-gray-300 rounded-lg bg-white hover:bg-gray-50 disabled:opacity-50 disabled:cursor-not-allowed';

const isFrom = (role) => (message) => message.role === role;

// Drop Markdown symbols so the shortened answer reads as plain text
function toPlainText(text) {
  return text
    .replace(/```/g, '')
    .replace(/!?\[([^\]]*)\]\([^)]*\)/g, '$1')
    .replace(/^\s{0,3}(#{1,6}|[-*+]|>|\d+\.)\s+/gm, '')
    .replace(/(\*\*|__|\*|`)/g, '')
    .replace(/\s+/g, ' ')
    .trim();
}

function truncate(text, maxLength = 90) {
  return text.length <= maxLength ? text : `${text.substring(0, maxLength)}...`;
}

/**
 * @param {string|null} patientMrn - Whose conversations, or null for everyone's
 * @param {number} version - Changes when there is something new to load
 * @param {Function|null} nameOf - Says who a conversation is about, when the list mixes patients
 */
export default function ChatHistory({ patientMrn, version, nameOf, openId, onOpen }) {
  const [paging, setPaging] = useState({ patientMrn, skip: 0 });
  const [round, setRound] = useState(0);
  const [result, setResult] = useState({ patientMrn: undefined, data: null, error: null });
  const skip = paging.patientMrn === patientMrn ? paging.skip : 0;

  useEffect(() => {
    let current = true; // A late answer to an earlier request is ignored
    fetchChatLogs({ patientMrn, skip, limit: PAGE_SIZE })
      .then((data) => current && setResult({ patientMrn, skip, data, error: null }))
      .catch((error) => current && setResult({ patientMrn, skip, data: null, error: error.message }));
    return () => { current = false; };
  }, [patientMrn, skip, version, round]);

  // Never show one patient's list under another
  const { data, error } = result.patientMrn === patientMrn && result.skip === skip ? result : {};

  if (error) {
    return (
      <div role="alert" className="bg-red-50 border border-red-200 text-red-700 px-4 py-3 rounded-lg break-words">
        <strong>Error:</strong> {error}
        <button type="button" onClick={() => setRound((n) => n + 1)} className="ml-4 underline">Retry</button>
      </div>
    );
  }
  if (!data) return <p className="py-6 text-center text-sm text-gray-500">Loading chat history...</p>;
  if (data.total === 0) return <p className="py-6 text-center text-sm text-gray-500">No conversations yet.</p>;

  const pages = Math.ceil(data.total / PAGE_SIZE);
  return (
    <div>
      <ul className="divide-y divide-gray-200 border border-gray-200 rounded-lg bg-white overflow-hidden">
        {data.items.map((log) => {
          const asked = (log.messages || []).filter(isFrom('user'));
          return (
          <li key={log.conversation_id}>
            <button
              type="button"
              onClick={() => onOpen(log)}
              aria-current={log.conversation_id === openId ? 'true' : undefined}
              className="w-full text-left px-3 py-2 hover:bg-gray-50 aria-[current]:bg-blue-50 break-words"
            >
              <span className="block text-xs text-gray-500">
                {new Date(log.ended_at || log.started_at).toLocaleString()}{asked.length > 1 && ` · ${asked.length} questions`}{nameOf && ` · ${nameOf(log.patient_mrn)}`}
              </span>
              <span className="block text-sm font-medium text-gray-900">{truncate(asked[0]?.content || '')}</span>
              <span className="block text-sm text-gray-500">{truncate(toPlainText(log.messages?.findLast(isFrom('assistant'))?.content || ''))}</span>
            </button>
          </li>
          );
        })}
      </ul>
      {pages > 1 && (
        <div className="flex items-center justify-between mt-3">
          <button type="button" className={pageButton} disabled={skip === 0}
            onClick={() => setPaging({ patientMrn, skip: skip - PAGE_SIZE })}>Previous</button>
          <span className="text-sm text-gray-600">Page {skip / PAGE_SIZE + 1} of {pages}</span>
          <button type="button" className={pageButton} disabled={skip + PAGE_SIZE >= data.total}
            onClick={() => setPaging({ patientMrn, skip: skip + PAGE_SIZE })}>Next</button>
        </div>
      )}
    </div>
  );
}
