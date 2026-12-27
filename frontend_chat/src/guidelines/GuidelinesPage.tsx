// The Guidelines tab, for the admin: questions about public guidelines and Medicare coverage, answered from their passages.
import { useEffect, useRef, useState } from 'react';
import Ask from './Ask';
import Connect from './Connect';
import { DocumentList, DocumentPage } from './Documents';
import Search from './Search';
import { askHref, connectHref, documentsHref, searchHref } from './words';

const PAGES = [
  { view: '', href: askHref, label: 'Ask' },
  { view: 'search', href: searchHref, label: 'Search' },
  { view: 'documents', href: documentsHref, label: 'Documents' },
  { view: 'connect', href: connectHref, label: 'Connect' },
];

function decode(text: string) {
  try {
    return decodeURIComponent(text);
  } catch {
    return '';
  }
}

export default function GuidelinesPage({ path }: { path: string }) {
  const [first = '', ...rest] = path.split('/');
  const current = PAGES.find((p) => p.view === first) ?? PAGES[0];
  const id = current.view === 'documents' ? decode(rest.join('/')) : '';
  const [filter, setFilter] = useState(''); // Kept while a document is open
  const box = useRef<HTMLDivElement>(null);
  const shown = useRef(path);

  // Another page inside the tab: start at its top, and tell a screen reader
  useEffect(() => {
    if (shown.current === path) return;
    shown.current = path;
    window.scrollTo(0, 0);
    box.current?.focus({ preventScroll: true });
  }, [path]);

  return (
    <div className="space-y-5">
      <header>
        <h2 className="text-2xl font-bold text-gray-900">Guidelines</h2>
        <p className="mt-1 max-w-prose text-gray-700">
          Ask about preventive care guidelines and Medicare coverage. Each sentence of an answer points to the passage it came from.
        </p>
        <p className="mt-1 max-w-prose text-sm font-medium text-gray-900">
          A demo, not medical advice. Text from USPSTF, CDC and CMS, who don’t endorse it. Open the source for the current version.
        </p>
      </header>
      <nav aria-label="Guidelines pages" className="flex flex-wrap gap-1.5 sm:gap-2">
        {PAGES.map((p) => (
          <a
            key={p.href}
            href={p.href}
            aria-current={p === current ? 'page' : undefined}
            className={`rounded-full border px-3 py-1.5 sm:px-4 text-sm font-medium focus-visible:outline-3 focus-visible:outline-offset-2 focus-visible:outline-blue-300 ${
              p === current ? 'border-blue-600 bg-blue-600 text-white' : 'border-gray-300 bg-white text-gray-800 hover:bg-gray-50'
            }`}
          >
            {p.label}
          </a>
        ))}
      </nav>
      <div ref={box} tabIndex={-1} role="region" aria-label={current.label} className="min-w-0 outline-none">
        {/* Hidden, not removed, so a question under way or its answer survives a look at another of these pages */}
        <div hidden={current.view !== ''}><Ask /></div>
        <div hidden={current.view !== 'search'}><Search /></div>
        {current.view === 'documents' && (id ? <DocumentPage key={id} id={id} /> : <DocumentList filter={filter} onFilter={setFilter} />)}
        {current.view === 'connect' && <Connect />}
      </div>
    </div>
  );
}
