// The pages inside the Agents tab. Their addresses follow #agents, and survive a reload and the back button.

export type Route =
  | { page: 'results' }
  | { page: 'queue' }
  | { page: 'runs'; scenario: string; version: number }
  | { page: 'run'; id: string }
  | { page: 'try' }
  | { page: 'case'; id: string }
  | { page: 'test'; id: string }
  | { page: 'controls' }
  | { page: 'experiments' }
  | { page: 'recorded'; id: string }
  | { page: 'experiment'; id: string }
  | { page: 'experiment-run'; id: string; show: string }
  | { page: 'experiment-session'; id: string; n: number };

function decode(text: string): string {
  try {
    return decodeURIComponent(text);
  } catch {
    return '';
  }
}

/** What the address asks for, from the part after "agents/". Anything unknown is the results */
export function readRoute(path: string): Route {
  const [page, first = '', second = '', third = ''] = path.split('/').map(decode);
  if (page === 'run' && first) return { page, id: first };
  if (page === 'case' && first) return { page, id: first };
  if (page === 'test' && first) return { page, id: first };
  if (page === 'runs' && first && Number(second)) return { page, scenario: first, version: Number(second) };
  if (page === 'queue' || page === 'try' || page === 'controls') return { page };
  if (page === 'recorded' && first) return { page, id: first };
  if (page === 'experiments') return first ? { page: 'experiment', id: first } : { page };
  if (page === 'experiment-runs' && first) {
    if (Number(second) > 0) return { page: 'experiment-session', id: first, n: Number(second) };
    return { page: 'experiment-run', id: first, show: second === 'show' && third ? third : 'all' };
  }
  return { page: 'results' };
}

const part = encodeURIComponent;

export const resultsHref = '#agents';
export const queueHref = '#agents/queue';
export const tryHref = '#agents/try';
export const controlsHref = '#agents/controls';
export const runHref = (id: string) => `#agents/run/${part(id)}`;
export const caseHref = (id: string) => `#agents/case/${part(id)}`;
export const testHref = (id: string) => `#agents/test/${part(id)}`;
export const runsHref = (scenario: string, version: number) => `#agents/runs/${part(scenario)}/${version}`;
export const experimentsHref = '#agents/experiments';
export const experimentHref = (id: string) => `#agents/experiments/${part(id)}`;
export const experimentRunHref = (id: string, show = 'all') =>
  `#agents/experiment-runs/${part(id)}${show === 'all' ? '' : `/show/${part(show)}`}`;
export const experimentSessionHref = (id: string, n: number) => `#agents/experiment-runs/${part(id)}/${n}`;
export const recordedHref = (id: string) => `#agents/recorded/${part(id)}`;
