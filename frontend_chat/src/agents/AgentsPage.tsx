// The Agents tab, for the admin: what the agents did, what waits for a person, and what the agents may do.
import { useEffect, useRef } from 'react';
import { fetchQueue } from './api';
import { RunPage, LiveCasePage } from './CasePages';
import ControlsPage from './ControlsPage';
import ExperimentPage from './ExperimentPage';
import ExperimentRunPage from './ExperimentRunPage';
import ExperimentSessionPage from './ExperimentSessionPage';
import ExperimentsPage from './ExperimentsPage';
import QueuePage from './QueuePage';
import RecordedPage from './RecordedPage';
import ResultsPage from './ResultsPage';
import RunsPage from './RunsPage';
import SavedTestPage from './SavedTestPage';
import TryPage from './TryPage';
import { controlsHref, experimentsHref, queueHref, readRoute, resultsHref, tryHref, type Route } from './route';
import useLoad from './useLoad';

const SECTIONS: { href: string; label: string; pages: Route['page'][] }[] = [
  { href: resultsHref, label: 'Results', pages: ['results', 'runs', 'run'] },
  { href: queueHref, label: 'Queue', pages: ['queue'] },
  { href: tryHref, label: 'Try it', pages: ['try', 'case', 'test'] },
  { href: controlsHref, label: 'Controls', pages: ['controls'] },
  { href: experimentsHref, label: 'Experiments', pages: ['experiments', 'experiment', 'experiment-run', 'experiment-session', 'recorded'] },
];

function content(route: Exclude<Route, { page: 'queue' }>) {
  switch (route.page) {
    case 'runs': return <RunsPage key={`${route.scenario}/${route.version}`} scenario={route.scenario} version={route.version} />;
    case 'run': return <RunPage key={route.id} id={route.id} />;
    case 'case': return <LiveCasePage key={route.id} id={route.id} />;
    case 'test': return <SavedTestPage key={route.id} id={route.id} />;
    case 'try': return <TryPage />;
    case 'controls': return <ControlsPage />;
    case 'results': return <ResultsPage />;
    case 'experiments': return <ExperimentsPage />;
    case 'recorded': return <RecordedPage key={route.id} id={route.id} />;
    case 'experiment': return <ExperimentPage key={route.id} id={route.id} />;
    case 'experiment-run': return <ExperimentRunPage key={route.id} id={route.id} show={route.show} />;
    case 'experiment-session': return <ExperimentSessionPage key={`${route.id}/${route.n}`} id={route.id} n={route.n} />;
  }
}

export default function AgentsPage({ path }: { path: string }) {
  const route = readRoute(path);
  const box = useRef<HTMLDivElement>(null);
  const shown = useRef(path);
  // Loaded here, because the number of open items is on the section link
  const queue = useLoad('queue', fetchQueue);
  const { reload } = queue;
  const open = queue.data?.open ?? 0;

  // Another page inside the tab: start at its top, and tell a screen reader
  useEffect(() => {
    if (shown.current === path) return;
    const [before, now] = [readRoute(shown.current), readRoute(path)];
    shown.current = path;
    if (before.page === 'experiment-run' && now.page === 'experiment-run' && before.id === now.id) return;
    window.scrollTo(0, 0);
    box.current?.focus({ preventScroll: true });
    reload();
  }, [path, reload]);

  const section = SECTIONS.find((s) => s.pages.includes(route.page)) ?? SECTIONS[0];

  return (
    <div className="space-y-5">
      <header>
        <h2 className="text-2xl font-bold text-gray-900">Agents</h2>
        <p className="mt-1 max-w-prose text-gray-700">
          One agent, an AI model that can use a few tools, finds out why a lab result never arrived and tries to fix it. Another looks at new
          results before patients hear about unusual ones. What matters needs a person’s approval. Experiments test what the chat answers, and keep the earlier tests of the agents.
        </p>
      </header>
      <nav aria-label="Agent pages" className="flex flex-wrap gap-2">
        {SECTIONS.map((s) => (
          <a
            key={s.href}
            href={s.href}
            aria-current={s === section ? 'page' : undefined}
            aria-label={s.href === queueHref && open > 0 ? `Queue, ${open} open` : undefined}
            className={`rounded-full border px-4 py-1.5 text-sm font-medium focus-visible:outline-3 focus-visible:outline-offset-2 focus-visible:outline-blue-300 ${
              s === section ? 'border-blue-600 bg-blue-600 text-white' : 'border-gray-300 bg-white text-gray-800 hover:bg-gray-50'
            }`}
          >
            {s.label}
            {s.href === queueHref && open > 0 && (
              <span aria-hidden="true" className={`ml-2 rounded-full px-1.5 text-xs font-semibold ${s === section ? 'bg-white text-blue-700' : 'bg-gray-200 text-gray-900'}`}>{open}</span>
            )}
          </a>
        ))}
      </nav>
      <div ref={box} tabIndex={-1} role="region" aria-label={section.label} className="min-w-0 space-y-5 outline-none">
        {route.page === 'queue' ? <QueuePage queue={queue} /> : content(route)}
      </div>
    </div>
  );
}
