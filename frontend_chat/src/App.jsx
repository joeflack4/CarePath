// CarePath Frontend Application
import { useEffect, useState } from 'react';
import TabNav from './components/TabNav';
import { DEFAULT_PAGE, PAGES } from './pages';
import { goTo } from './services/navigate';

// The page named in the address (/#chat, /#patient/MRN1001), or the default
function pageFromAddress() {
  const [path, query] = window.location.hash.slice(1).split('?');
  const [id, param] = path.split('/');
  const page = PAGES.find((p) => p.id === id) || PAGES.find((p) => p.id === DEFAULT_PAGE);
  return { page, param, result: new URLSearchParams(query).get('growth') };
}

function App() {
  const [{ page: activePage, param, result }, setAddress] = useState(pageFromAddress);

  useEffect(() => {
    const update = () => setAddress(pageFromAddress());
    window.addEventListener('hashchange', update);
    return () => window.removeEventListener('hashchange', update);
  }, []);

  // Chat state persists across tab switches
  const [chatState, setChatState] = useState({
    query: '',
    patientMrn: 'P000123',
    llmMode: '',  // Empty string means use server default
    response: null,
    isLoading: false,
    error: null,
    fromRecord: false,  // Opened from a patient page
  });

  function handleChatStateChange(updates) {
    setChatState(prev => ({ ...prev, ...updates }));
  }

  // "Ask about this" on a patient page: open the chat with the patient and a question filled in
  function handleAsk(patientMrn, query) {
    handleChatStateChange({ patientMrn, query, response: null, error: null, fromRecord: true });
    goTo('chat');
    window.scrollTo(0, 0);
  }

  const width = activePage.wide ? 'max-w-6xl' : 'max-w-4xl';

  return (
    <div className="min-h-screen bg-gray-50">
      {/* Header */}
      <header className="bg-white shadow-sm">
        <div className={`${width} mx-auto px-4 sm:px-6 py-4 flex flex-wrap items-end justify-between gap-x-6 gap-y-1`}>
          <div>
            <h1 className="text-2xl font-bold text-gray-900">CarePath</h1>
            <p className="text-sm text-gray-500">AI-Powered Health Assistant</p>
          </div>
          <p className="text-sm text-gray-600">Demo with synthetic data. Not for clinical use.</p>
        </div>
      </header>

      {/* Main Content */}
      <main className={`${width} mx-auto px-4 sm:px-6 py-6`}>
        {/* Tab Navigation */}
        <TabNav tabs={PAGES} activeTab={activePage.id} onTabChange={goTo} />

        {/* Tab Content */}
        <div className="mt-6">
          {activePage.render({
            chatState, onChatStateChange: handleChatStateChange, param, result, onAsk: handleAsk,
          })}
        </div>
      </main>

      {/* Footer */}
      <footer className="mt-auto py-6 text-center text-sm text-gray-400">
        CarePath Demo &copy; {new Date().getFullYear()} &middot; All patients are synthetic data
      </footer>
    </div>
  );
}

export default App;
