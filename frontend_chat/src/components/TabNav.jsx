// Tab Navigation Component

export default function TabNav({ tabs, activeTab, onTabChange }) {
  return (
    <div className="border-b border-gray-200">
      <nav aria-label="Pages" className="-mb-px flex gap-x-8 overflow-x-auto">
        {tabs.map((tab) => (
          <button
            key={tab.id}
            type="button"
            aria-current={activeTab === tab.id ? 'page' : undefined}
            onClick={() => onTabChange(tab.id)}
            className={`
              rounded-t px-1 py-4 border-b-2 whitespace-nowrap font-medium text-sm transition-colors
              focus-visible:outline-3 focus-visible:-outline-offset-3 focus-visible:outline-blue-300
              ${
                activeTab === tab.id
                  ? 'border-blue-600 text-blue-700'
                  : 'border-transparent text-gray-600 hover:text-gray-800 hover:border-gray-300'
              }
            `}
          >
            {tab.label}
          </button>
        ))}
      </nav>
    </div>
  );
}
