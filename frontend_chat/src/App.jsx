// CarePath Frontend Application
import { useEffect, useState } from 'react';
import TabNav from './components/TabNav';
import { DEFAULT_PAGE, PAGES } from './pages';

// The page named in the address (/#chat), or the default
function pageFromAddress() {
  const id = window.location.hash.slice(1);
  return PAGES.find((page) => page.id === id) || PAGES.find((page) => page.id === DEFAULT_PAGE);
}

function App() {
  const [activePage, setActivePage] = useState(pageFromAddress);

  useEffect(() => {
    const update = () => setActivePage(pageFromAddress());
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
  });

  function handleChatStateChange(updates) {
    setChatState(prev => ({ ...prev, ...updates }));
  }

  return (
    <div className="min-h-screen bg-gray-50">
      {/* Header */}
      <header className="bg-white shadow-sm">
        <div className="max-w-4xl mx-auto px-6 py-4">
          <h1 className="text-2xl font-bold text-gray-900">CarePath</h1>
          <p className="text-sm text-gray-500">AI-Powered Health Assistant</p>
        </div>
      </header>

      {/* Main Content */}
      <main className="max-w-4xl mx-auto px-6 py-6">
        {/* Tab Navigation */}
        <TabNav tabs={PAGES} activeTab={activePage.id} onTabChange={(id) => { window.location.hash = id; }} />

        {/* Tab Content */}
        <div className="mt-6">
          {activePage.render({ chatState, onChatStateChange: handleChatStateChange })}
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
