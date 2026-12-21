// Stand-in until the new Chat tab replaces this file: the old chat and its history, for one patient.
import { useEffect, useState } from 'react';
import Chat from './Chat';
import ChatHistory from './ChatHistory';

const EMPTY = { query: '', llmMode: '', response: null, isLoading: false, error: null, fromRecord: false };

export default function ChatPage({ patient, ask, onAskDone }) {
  const [chat, setChat] = useState(EMPTY);
  const [history, setHistory] = useState(false);

  useEffect(() => {
    if (!ask) return;
    setChat({ ...EMPTY, query: ask.question, fromRecord: true });
    setHistory(false);
    onAskDone();
  }, [ask, onAskDone]);

  return (
    <div className="max-w-4xl space-y-6">
      <button type="button" className="text-sm font-medium text-blue-700 hover:underline" onClick={() => setHistory(!history)}>
        {history ? 'Back to the chat' : 'Chat History'}
      </button>
      {history
        ? <ChatHistory />
        : <Chat chatState={{ ...chat, patientMrn: patient?.mrn ?? '' }} onStateChange={(updates) => setChat((old) => ({ ...old, ...updates }))} />}
    </div>
  );
}
