// Start a case from a fixed list, and find the cases this visitor started before.
import { useEffect, useRef, useState, type FormEvent } from 'react';
import { linkButton, primaryButton } from '../components/patient/Panel';
import { fetchCases, fetchScenarios, fetchTests, startCase } from './api';
import { ENDINGS, time, verdict, words } from './format';
import { caseHref, testHref } from './route';
import type { CaseSummary } from './types';
import { Badge, ErrorNote, Loading, Notice, Panel } from './ui';
import useLoad from './useLoad';

const EVERY_MS = 1000;

/**
 * Start a case and open its page as soon as there is one. The server answers only when the case ends or waits,
 * so meanwhile look for the new case in the list.
 */
function useStart() {
  const [starting, setStarting] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const here = useRef(true); // False once the person has gone elsewhere, so they aren't pulled back
  const timer = useRef<number>(undefined);
  useEffect(() => {
    here.current = true;
    return () => {
      here.current = false;
      window.clearTimeout(timer.current);
    };
  }, []);

  async function start(scenario: string, version: number) {
    setStarting(true);
    setError(null);
    let over = false;
    function open(id: string) {
      if (over || !here.current) return;
      over = true;
      window.clearTimeout(timer.current);
      window.location.hash = caseHref(id);
    }
    try {
      const before = new Set((await fetchCases()).map((c) => c.id));
      const look = async () => {
        const found = (await fetchCases().catch((): CaseSummary[] => []))
          .find((c) => !before.has(c.id) && c.scenario === scenario && c.version === version);
        if (found) open(found.id);
        else if (!over && here.current) timer.current = window.setTimeout(() => void look(), EVERY_MS);
      };
      const answer = startCase(scenario, version);
      timer.current = window.setTimeout(() => void look(), EVERY_MS / 2);
      const started = await answer;
      if (started?.id) open(started.id);
    } catch (e) {
      if (!over && here.current) setError(e);
      over = true;
      window.clearTimeout(timer.current);
    }
    if (here.current) setStarting(false);
  }

  return { start, starting, error };
}

export default function TryPage() {
  const scenarios = useLoad('scenarios', fetchScenarios);
  const cases = useLoad('cases', fetchCases);
  const tests = useLoad('tests', fetchTests);
  const { start, starting, error } = useStart();
  const [picked, setPicked] = useState<{ scenario?: string; version?: number }>({});

  if (!scenarios.data) {
    return scenarios.error ? <ErrorNote error={scenarios.error} onRetry={scenarios.reload} /> : <Loading what="the test cases" />;
  }
  const { items, versions, default_version: normal, model, survives_restart: kept } = scenarios.data;
  const scenario = items.find((s) => s.id === picked.scenario) ?? items[0];
  const version = picked.version ?? versions.find((v) => v.version === normal)?.version ?? versions.at(-1)?.version;
  const earlier = [...(cases.data ?? [])].sort((a, b) => b.started_at.localeCompare(a.started_at));

  function submit(event: FormEvent) {
    event.preventDefault();
    if (scenario && version !== undefined) void start(scenario.id, version).then(cases.reload);
  }

  return (
    <>
      <div>
        <h3 className="text-xl font-semibold text-gray-900">Try it</h3>
        <p className="mt-1 max-w-prose text-gray-700">
          Pick a test case and watch the agent work on it. If it wants to change something that matters, you decide.
        </p>
      </div>
      {!kept && <Notice tone="warn">Your cases are kept only while the app runs. They are lost when it restarts.</Notice>}
      {model === 'scripted' && <Notice tone="plain">This copy of the app has no real model, so a script stands in for it.</Notice>}

      <Panel heading="h4" id="start" title="Start a case">
        {!scenario || version === undefined ? <p className="text-sm text-gray-700">There are no test cases to start.</p> : (
          <form onSubmit={submit} className="space-y-4">
            <div>
              <label htmlFor="scenario" className="mb-1 block text-sm font-semibold text-gray-900">Test case</label>
              <select
                id="scenario"
                value={scenario.id}
                onChange={(event) => setPicked((old) => ({ ...old, scenario: event.target.value }))}
                className="w-full max-w-xl rounded-lg border border-gray-400 bg-white px-3 py-2 text-sm text-gray-900 focus-visible:outline-3 focus-visible:outline-offset-2 focus-visible:outline-blue-300"
              >
                {items.map((s) => <option key={s.id} value={s.id}>{s.title}{s.planted_fault ? ' (planted fault)' : ''}</option>)}
              </select>
            </div>
            <div className="space-y-2 text-sm">
              <p className="text-gray-700">The clinic writes:</p>
              <blockquote className="border-l-4 border-gray-300 pl-3 text-gray-900">{scenario.request}</blockquote>
              <p className="text-gray-700">Should end: <strong className="text-gray-900">{ENDINGS[scenario.expected].toLowerCase()}</strong></p>
              {scenario.planted_fault && (
                <p><Badge tone="warn">Planted fault: {words(scenario.planted_fault)}</Badge> <span className="text-gray-700">We make a tool misbehave on purpose.</span></p>
              )}
            </div>
            <fieldset>
              <legend className="mb-1 text-sm font-semibold text-gray-900">Version of the agent</legend>
              <div className="flex flex-wrap gap-x-5 gap-y-1">
                {versions.map((v) => (
                  <label key={v.version} className="flex items-center gap-2 py-1 text-sm text-gray-900">
                    <input
                      type="radio"
                      name="version"
                      className="size-4 accent-blue-600"
                      checked={v.version === version}
                      onChange={() => setPicked((old) => ({ ...old, version: v.version }))}
                    />
                    {v.label.includes(String(v.version)) ? v.label : `Version ${v.version}: ${v.label}`}
                  </label>
                ))}
              </div>
            </fieldset>
            <button type="submit" className={primaryButton} disabled={starting}>{starting ? 'Starting…' : 'Start the case'}</button>
            <p role="status" className="sr-only">{starting ? 'Starting the case.' : ''}</p>
            {error !== null && <ErrorNote error={error} doing="start" />}
          </form>
        )}
      </Panel>

      <Panel heading="h4" id="earlier" title="Your earlier cases">
        {!cases.data && (cases.error ? <ErrorNote error={cases.error} onRetry={cases.reload} /> : <p role="status" className="text-sm text-gray-600">Loading your cases…</p>)}
        {cases.data && earlier.length === 0 && <p className="text-sm text-gray-700">You haven’t started a case yet.</p>}
        {earlier.length > 0 && (
          <ul aria-label="Your earlier cases" className="divide-y divide-gray-100">
            {earlier.map((c) => {
              const { tone, text } = verdict(c);
              return (
                <li key={c.id} className="flex flex-wrap items-center justify-between gap-x-4 gap-y-1 py-3">
                  <div className="min-w-0">
                    <a className={linkButton} href={caseHref(c.id)}>{c.title}</a>
                    <p className="text-sm text-gray-600">Version {c.version}, {time(c.started_at)}</p>
                  </div>
                  <Badge tone={tone}>{text}</Badge>
                </li>
              );
            })}
          </ul>
        )}
      </Panel>

      {tests.data && tests.data.length > 0 && (
        <Panel heading="h4" id="tests" title="Your test cases">
          <ul aria-label="Your test cases" className="divide-y divide-gray-100">
            {tests.data.map((t) => (
              <li key={t.id} className="flex flex-wrap items-center justify-between gap-x-4 gap-y-1 py-3">
                <div className="min-w-0">
                  <a className={linkButton} href={testHref(t.id)}>{t.title}<span className="sr-only">, test case</span></a>
                  <p className="text-sm text-gray-600">Made from a case on version {t.before.version}, {time(t.created_at)}</p>
                </div>
                <span className="flex flex-wrap gap-2">
                  {t.runs.length === 0 && <Badge tone="plain">Not run yet</Badge>}
                  {t.runs.map((r) => (
                    <Badge key={r.version} tone={r.model_failed ? 'plain' : r.right ? 'good' : 'bad'}>
                      Version {r.version}: {r.model_failed ? 'cut short' : r.right ? 'right' : 'wrong'}
                    </Badge>
                  ))}
                </span>
              </li>
            ))}
          </ul>
        </Panel>
      )}
    </>
  );
}
