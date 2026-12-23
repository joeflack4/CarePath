// Tab Navigation Component

export default function TabNav({ tabs, activeTab, onTabChange, children }) {
  return (
    <div className="flex flex-wrap items-center justify-between gap-x-4 border-b border-gray-200">
      <nav aria-label="Pages" className="-mb-px flex max-w-full gap-x-1.5 overflow-x-auto min-[440px]:gap-x-3 sm:gap-x-8">
        {tabs.map((tab) => (
          <button
            key={tab.id}
            type="button"
            aria-current={activeTab === tab.id ? 'page' : undefined}
            aria-label={tab.count ? `${tab.label}, ${tab.countWords}` : undefined}
            onClick={() => onTabChange(tab.id)}
            className={`
              rounded-t px-0 py-4 min-[440px]:px-1 border-b-2 whitespace-nowrap font-medium text-sm transition-colors
              focus-visible:outline-3 focus-visible:-outline-offset-3 focus-visible:outline-blue-300
              ${
                activeTab === tab.id
                  ? 'border-blue-600 text-blue-700'
                  : 'border-transparent text-gray-600 hover:text-gray-800 hover:border-gray-300'
              }
            `}
          >
            {tab.label}
            {tab.count > 0 && <span aria-hidden="true"> ({tab.count})</span>}
          </button>
        ))}
      </nav>
      {children}
    </div>
  );
}
