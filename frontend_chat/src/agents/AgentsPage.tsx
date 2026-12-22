// The Agents tab, for the admin: what the clinic service agent said, against what the patient's record confirms.
import { useEffect, useRef } from 'react';
import { RunPage, LiveCasePage } from './CasePages';
import ControlsPage from './ControlsPage';
import ResultsPage from './ResultsPage';
import RunsPage from './RunsPage';
import TryPage from './TryPage';
import { controlsHref, readRoute, resultsHref, tryHref, type Route } from './route';

const SECTIONS: { href: string; label: string; pages: Route['page'][] }[] = [
  { href: resultsHref, label: 'Results', pages: ['results', 'runs', 'run'] },
  { href: tryHref, label: 'Try it', pages: ['try', 'case'] },
  { href: controlsHref, label: 'Controls', pages: ['controls'] },
];

function content(route: Route) {
  switch (route.page) {
    case 'runs': return <RunsPage key={`${route.scenario}/${route.version}`} scenario={route.scenario} version={route.version} />;
    case 'run': return <RunPage key={route.id} id={route.id} />;
    case 'case': return <LiveCasePage key={route.id} id={route.id} />;
    case 'try': return <TryPage />;
    case 'controls': return <ControlsPage />;
    case 'results': return <ResultsPage />;
  }
}

export default function AgentsPage({ path }: { path: string }) {
  const route = readRoute(path);
  const box = useRef<HTMLDivElement>(null);
  const shown = useRef(path);

  // Another page inside the tab: start at its top, and tell a screen reader
  useEffect(() => {
    if (shown.current === path) return;
    shown.current = path;
    window.scrollTo(0, 0);
    box.current?.focus({ preventScroll: true });
  }, [path]);

  const section = SECTIONS.find((s) => s.pages.includes(route.page)) ?? SECTIONS[0];

  return (
    <div className="space-y-5">
      <header>
        <h2 className="text-2xl font-bold text-gray-900">Agents</h2>
        <p className="mt-1 max-w-prose text-gray-700">
          A clinic says a lab result never arrived. An agent, an AI model that can use a few tools, finds out why and tries to fix it.
          Changes that matter need a person’s approval.
        </p>
      </header>
      <nav aria-label="Agent pages" className="flex flex-wrap gap-2">
        {SECTIONS.map((s) => (
          <a
            key={s.href}
            href={s.href}
            aria-current={s === section ? 'page' : undefined}
            className={`rounded-full border px-4 py-1.5 text-sm font-medium focus-visible:outline-3 focus-visible:outline-offset-2 focus-visible:outline-blue-300 ${
              s === section ? 'border-blue-600 bg-blue-600 text-white' : 'border-gray-300 bg-white text-gray-800 hover:bg-gray-50'
            }`}
          >
            {s.label}
          </a>
        ))}
      </nav>
      <div ref={box} tabIndex={-1} role="region" aria-label={section.label} className="min-w-0 space-y-5 outline-none">
        {content(route)}
      </div>
    </div>
  );
}
