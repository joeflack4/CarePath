// Tab Navigation Component
import { useEffect, useRef } from 'react';

export default function TabNav({ tabs, activeTab, onTabChange, children }) {
  const bar = useRef(null);

  // Where the tabs don't all fit, the open one is brought into the bar. Only the bar scrolls, never the page
  useEffect(() => {
    const open = bar.current.querySelector('[aria-current]');
    if (!open) return;
    const { left, right } = open.getBoundingClientRect();
    const box = bar.current.getBoundingClientRect();
    bar.current.scrollLeft += Math.max(0, right - box.right) - Math.max(0, box.left - left);
  }, [activeTab, tabs.length]);

  return (
    <div className="flex flex-wrap items-center justify-between gap-x-4 border-b border-gray-200">
      <nav ref={bar} aria-label="Pages" className="-mb-px flex max-w-full gap-x-1 overflow-x-auto min-[440px]:gap-x-3 sm:gap-x-8">
        {tabs.map((tab) => (
          <button
            key={tab.id}
            type="button"
            aria-current={activeTab === tab.id ? 'page' : undefined}
            aria-label={tab.count ? `${tab.label}, ${tab.countWords}` : undefined}
            onClick={() => onTabChange(tab.id)}
            className={`
              rounded-t px-0 py-4 min-[440px]:px-1 border-b-2 whitespace-nowrap font-medium ${tabs.length > 7 ? 'text-xs min-[440px]:text-sm' : 'text-sm'} transition-colors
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
