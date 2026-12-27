// How an answer was found: each step of the agent, and what it cost.
import { Badge } from '../agents/ui';
import type { Answer, Step } from './types';
import { STEPS } from './words';

const count = (n: number, word: string) => `${n} ${word}${n === 1 ? '' : 's'}`;

function Detail({ step }: { step: Step }) {
  const { tool, arguments: asked, found, passed, problems } = step.detail ?? {};
  return (
    <>
      {tool && (
        <p>
          Looked with <code className="rounded bg-gray-100 px-1">{tool}</code>
          {asked && Object.keys(asked).length > 0 && `: ${Object.entries(asked).map(([name, value]) => `${name} “${String(value)}”`).join(', ')}`}
        </p>
      )}
      {found && (found.length === 0 ? <p>Found nothing.</p> : (
        <ul className="list-disc pl-5">
          {found.map((f, index) => (
            <li key={index}>{f.title}{f.section && `, ${f.section}`} <span className="text-gray-600">(score {f.score.toFixed(2)})</span></li>
          ))}
        </ul>
      ))}
      {passed !== undefined && <p><Badge tone={passed ? 'good' : 'warn'}>{passed ? '✓ Passed' : '! Did not pass'}</Badge></p>}
      {problems && problems.length > 0 && (
        <ul className="list-disc pl-5">{problems.map((problem, index) => <li key={index}>{problem}</li>)}</ul>
      )}
    </>
  );
}

export default function Trace({ answer }: { answer: Answer }) {
  return (
    <details className="rounded-xl border border-gray-200 bg-white p-4 wrap-break-word sm:p-5">
      <summary className="cursor-pointer rounded font-semibold text-gray-900 focus-visible:outline-3 focus-visible:outline-blue-300">How it found this</summary>
      <ol className="mt-3 space-y-3">
        {answer.trace.map((step, index) => (
          <li key={index} className="space-y-1 border-l-2 border-gray-200 pl-3 text-sm text-gray-800">
            <p className="font-medium text-gray-900">
              {index + 1}. {STEPS[step.node] ?? step.node} <span className="font-normal text-gray-600">({step.seconds.toFixed(1)} s)</span>
            </p>
            {step.summary && <p>{step.summary}</p>}
            <Detail step={step} />
          </li>
        ))}
      </ol>
      <p className="mt-3 text-sm text-gray-600">
        {count(answer.calls, 'model call')} to {answer.model} · ${answer.cost_usd.toFixed(4)} · {answer.seconds.toFixed(1)} seconds
      </p>
    </details>
  );
}
