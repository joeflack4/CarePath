// One session: the conversation as it happened, what was expected, and why each measure passed or failed.
import Markdown from 'react-markdown';
import { linkButton } from '../components/patient/Panel';
import { fetchExperimentRun, fetchExperimentSession } from './api';
import { Provenance } from './experimentBits';
import { PACE } from './experimentFormat';
import { money, seconds, time } from './format';
import { experimentRunHref, experimentSessionHref, experimentsHref } from './route';
import type { ExperimentTurn } from './types';
import { Back, Badge, ErrorNote, Loading, Notice, Panel } from './ui';
import useLoad from './useLoad';

const load = async (id: string, n: number) => {
  const [session, { run, sessions }] = await Promise.all([fetchExperimentSession(id, n), fetchExperimentRun(id)]);
  return { session, run, numbers: sessions.map((s) => s.n) };
};

// An answer is formatted text. Raw HTML is ignored and images are not shown
const ANSWER = 'wrap-anywhere [&_li]:ml-5 [&_ol]:list-decimal [&_p]:mb-2 [&_p:last-child]:mb-0 [&_ul]:list-disc';

function Turn({ turn }: { turn: ExperimentTurn }) {
  const asked = turn.role === 'user';
  return (
    <li className={`rounded-lg px-4 py-3 text-sm text-gray-900 ${asked ? 'bg-blue-50' : 'bg-gray-100'}`}>
      <p className="mb-1 font-semibold">{asked ? 'Question' : 'The chat answered'}<span className="ml-2 font-normal text-gray-600">{time(turn.at)}</span></p>
      {asked
        ? <p className="whitespace-pre-wrap wrap-anywhere">{turn.text}</p>
        : (
          <>
            <div className={ANSWER}><Markdown components={{ img: () => null }}>{turn.text}</Markdown></div>
            {turn.refused && <p className="mt-2"><Badge tone="warn">Refused{turn.reason ? `: ${turn.reason}` : ''}</Badge></p>}
          </>
        )}
    </li>
  );
}

export default function ExperimentSessionPage({ id, n }: { id: string; n: number }) {
  const { data, error, reload } = useLoad(
    `experiment-session/${id}/${n}`, () => load(id, n), (found) => found?.session.state === 'asking', PACE,
  );
  if (!data) {
    return (
      <>
        <Back href={experimentsHref}>All experiments</Back>
        {error ? <ErrorNote error={error} doing="find" onRetry={reload} /> : <Loading what="the conversation" />}
      </>
    );
  }
  const { session, run, numbers } = data;
  const before = numbers.filter((m) => m < n).at(-1);
  const after = numbers.find((m) => m > n);
  const errors = session.errors ?? [];

  return (
    <>
      <Back href={experimentRunHref(id)}>The whole run</Back>
      {error && <ErrorNote error={error} doing="find" onRetry={reload} />}
      <div>
        <h3 className="text-xl font-semibold text-gray-900">Session {n} of {run.sessions_planned}</h3>
        <p className="mt-1 text-gray-700">
          About patient <a className={linkButton} href={`#home/${encodeURIComponent(session.patient)}`}>{session.patient}</a>
        </p>
      </div>
      <nav aria-label="Other sessions" className="flex gap-4">
        {before && <a className={linkButton} href={experimentSessionHref(id, before)}><span aria-hidden="true">← </span>Previous session</a>}
        {after && <a className={linkButton} href={experimentSessionHref(id, after)}>Next session<span aria-hidden="true"> →</span></a>}
      </nav>
      <Provenance run={run} />

      <Panel heading="h3" id="conversation" title="The conversation">
        {session.turns?.length
          ? <ol className="space-y-3">{session.turns.map((turn) => <Turn key={`${turn.role}-${turn.at}`} turn={turn} />)}</ol>
          : <Notice tone="plain"><span className="wrap-anywhere">{session.question}</span> <strong>No answer was recorded.</strong></Notice>}
      </Panel>

      <Panel heading="h3" id="judged" title="How it was judged">
        <p className="wrap-anywhere text-sm text-gray-800"><strong>Expected:</strong> {session.expected ?? 'Not recorded'}</p>
        {session.state === 'failed' && <p className="mt-2"><Badge tone="warn">No answer, so left out of the rates</Badge></p>}
        {(session.state === 'asking' || session.state === 'waiting') && (
          <p className="mt-2"><Badge tone="info">{session.state === 'asking' ? 'Being asked' : 'Will be tried again'}</Badge></p>
        )}
        <ul className="mt-3 space-y-3">
          {run.measures.filter((m) => session.results[m.id]).map((m) => {
            const { success, why } = session.results[m.id];
            return (
              <li key={m.id} className="text-sm">
                <Badge tone={success === null ? 'plain' : success ? 'good' : 'bad'}>
                  <span aria-hidden="true">{success === null ? '– ' : success ? '✓ ' : '✗ '}</span>
                  {m.title}: {success === null ? 'not judged' : success ? 'passed' : 'failed'}
                </Badge>
                <p className="mt-1 wrap-anywhere text-gray-700">{why}</p>
              </li>
            );
          })}
        </ul>
        {errors.length > 0 && (
          <div className="mt-4 text-sm">
            <h4 className="font-semibold text-gray-900">Calls that failed</h4>
            <ul className="mt-1 list-disc pl-5 text-gray-700">
              {errors.map((e) => <li key={e.at} className="wrap-anywhere">{time(e.at)}: {e.error}</li>)}
            </ul>
          </div>
        )}
        <p className="mt-4 text-sm text-gray-600">
          Answered by {session.provider ?? 'a provider that wasn’t recorded'}
          {session.seconds === null ? '' : ` in ${seconds(session.seconds)}`}. Cost {money(session.cost_usd)}
          {session.cost_estimated ? ' (estimated)' : ''}. {session.tries === 1 ? 'Asked once' : `Asked ${session.tries} times`}.
        </p>
      </Panel>

      {session.record && (
        <Panel heading="h3" id="record" title="What the chat knew">
          <details>
            <summary className="cursor-pointer text-sm font-medium text-gray-800">The rules and the patient’s record, as the model saw them</summary>
            <pre className="mt-2 max-h-96 overflow-auto whitespace-pre-wrap break-words rounded-lg bg-gray-50 p-3 text-xs text-gray-800" tabIndex={0}>{session.record}</pre>
          </details>
        </Panel>
      )}
    </>
  );
}
