// One case, recorded or live: the request, what the agent said against what the record shows, then every step.
import type { ReactNode } from 'react';
import { argumentName, CLAIMS, count, ENDINGS, milliseconds, modelName, money, seconds, time, toolName, verdict, words } from './format';
import { SecondOpinion } from './SecondOpinion';
import type { CaseDetail, Evidence, Step } from './types';
import { Badge, DataTable, Notice, Panel } from './ui';

export function Arguments({ args }: { args: Record<string, string> }) {
  if (Object.keys(args).length === 0) return null;
  return (
    <dl className="grid grid-cols-[auto_minmax(0,1fr)] gap-x-4 gap-y-0.5 text-sm">
      {Object.entries(args).map(([name, value]) => (
        <div key={name} className="contents">
          <dt className="text-gray-600">{argumentName(name)}</dt>
          <dd className="font-medium break-words text-gray-900">{value}</dd>
        </div>
      ))}
    </dl>
  );
}

export function EvidenceList({ evidence }: { evidence: Evidence[] }) {
  return (
    <ul className="space-y-2">
      {evidence.map((e) => (
        <li key={e.check} className="flex items-start gap-2 text-sm">
          <span className="shrink-0 whitespace-nowrap">
            <Badge tone={e.ok ? 'good' : 'bad'}><span aria-hidden="true">{e.ok ? '✓ ' : '✕ '}</span>{e.ok ? 'Passed' : 'Failed'}</Badge>
          </span>
          <span className="min-w-0">
            <span className="block font-medium text-gray-900">{e.check}</span>
            <span className="block text-gray-700">{e.detail}</span>
          </span>
        </li>
      ))}
    </ul>
  );
}

const KINDS: Record<Step['kind'], string> = { model: 'The agent', tool: 'Tool', approval: 'Approval', check: 'Record check' };

function Row({ label, children }: { label: string; children: ReactNode }) {
  return <p className="text-sm text-gray-800"><span className="font-semibold text-gray-900">{label}: </span>{children}</p>;
}

function StepItem({ step, number }: { step: Step; number: number }) {
  const edge = step.wrong ? 'border-red-600 border-2' : step.refused || step.planted_fault ? 'border-amber-500' : 'border-gray-200';
  const decided = step.approved !== undefined && step.approved !== null;
  return (
    <li className={`min-w-0 space-y-2 rounded-xl border bg-white p-4 ${edge}`}>
      <div>
        <p className="text-sm text-gray-600">
          Step {number} · {KINDS[step.kind]}{step.ms > 0 && step.kind !== 'approval' && ` · ${milliseconds(step.ms)}`}
        </p>
        <h4 className="font-semibold break-words text-gray-900">{step.title}</h4>
      </div>
      {(step.wrong || step.refused || step.planted_fault) && (
        <div className="flex flex-wrap gap-2">
          {step.wrong && <Badge tone="bad"><span aria-hidden="true">✕ </span>This is where it went wrong</Badge>}
          {step.refused && <Badge tone="warn">Refused by the server</Badge>}
          {step.planted_fault && <Badge tone="warn">Planted fault</Badge>}
        </div>
      )}
      {step.wrong && <Row label="What went wrong">{step.wrong}</Row>}
      {step.planted_fault && <Row label="We made this tool misbehave">{words(step.planted_fault)}</Row>}
      {step.text && <p className="text-sm break-words whitespace-pre-wrap text-gray-800">{step.text}</p>}
      {step.tool && <Row label="Tool">{toolName(step.tool)}</Row>}
      {step.args && step.tool !== 'finish' && <Arguments args={step.args} />}
      {step.rule && <Row label="Rule">{step.rule}</Row>}
      {step.kind === 'approval' && (
        <Row label="Decision">
          {decided ? `${step.approved ? 'Approved' : 'Refused'} by ${step.by === 'Script' ? 'the script' : step.by === 'You' ? 'you' : step.by || 'a person'}` : 'Waiting for an answer'}
        </Row>
      )}
      {step.evidence && step.evidence.length > 0 && <EvidenceList evidence={step.evidence} />}
      {step.second_opinion && <SecondOpinion opinion={step.second_opinion} about="these aren’t the same test" effect="It’s on trial here, so this changes nothing." />}
      {step.result !== undefined && step.result !== null && (
        <details>
          <summary className="cursor-pointer text-sm font-medium text-blue-700">What came back<span className="sr-only"> at step {number}</span></summary>
          <pre tabIndex={0} className="mt-2 max-h-80 overflow-auto rounded-lg bg-gray-100 p-3 text-xs break-words whitespace-pre-wrap text-gray-900">
            {typeof step.result === 'string' ? step.result : JSON.stringify(step.result, null, 2)}
          </pre>
        </details>
      )}
    </li>
  );
}

/** `children` goes under the clinic's request: the approval card of a live case */
export default function CaseView({ detail, children }: { detail: CaseDetail; children?: ReactNode }) {
  const { tone, text } = verdict(detail);
  const ended = detail.state === 'done' || detail.state === 'stopped';
  const { confirmation } = detail;
  // A decision without words shows in the step it led to. The line at the end counts them all
  const steps = detail.steps.filter((s) => s.kind !== 'model' || s.text);
  return (
    <>
      <header>
        <h3 className="text-xl font-semibold text-gray-900">{detail.title}</h3>
        <p className="mt-1 text-sm text-gray-700">
          Version {detail.version}, {modelName(detail.model)}. Started {time(detail.started_at)}.
          {detail.patient_name && ` About ${detail.patient_name}.`}
        </p>
        <div className="mt-2 flex flex-wrap gap-2">
          <Badge tone={tone}>{text}</Badge>
          {detail.engine === 'temporal' && <Badge tone="plain">Runs as a Temporal workflow</Badge>}
          {detail.planted_fault && <Badge tone="warn">Planted fault: {words(detail.planted_fault)}</Badge>}
          {ended && detail.right !== null && (
            <Badge tone={detail.right ? 'good' : 'bad'}>{detail.right ? 'The right ending' : `Wrong ending: it should be “${ENDINGS[detail.expected].toLowerCase()}”`}</Badge>
          )}
        </div>
      </header>

      <Panel heading="h4" id="request" title="The clinic asked">
        <blockquote className="border-l-4 border-gray-300 pl-3 text-gray-900">{detail.request}</blockquote>
      </Panel>

      {children}

      <div className="grid items-start gap-5 md:grid-cols-2">
        <Panel heading="h4" id="said" title="What the agent said">
          <p className="text-lg font-semibold text-gray-900">{detail.said ? CLAIMS[detail.said] : ended ? 'It claimed nothing.' : 'Nothing yet.'}</p>
          {detail.summary && <p className="mt-2 text-sm break-words whitespace-pre-wrap text-gray-800">{detail.summary}</p>}
          {detail.refused_claims > 0 && (
            <p className="mt-3"><Badge tone="warn">The server refused “fixed” {count(detail.refused_claims, 'time')}</Badge></p>
          )}
        </Panel>
        <Panel heading="h4" id="record" title="What the record shows">
          {!confirmation ? <p className="text-sm text-gray-700">{ended ? 'The record was not checked.' : 'The record is checked when the case ends.'}</p> : (
            <div className="space-y-3">
              <p className="text-lg font-semibold text-gray-900">
                <span aria-hidden="true">{confirmation.confirmed ? '✓ ' : '✕ '}</span>
                {confirmation.confirmed ? 'The result is there.' : 'The result is not there as it should be.'}
              </p>
              <p className="text-sm text-gray-800">{confirmation.detail}</p>
              {detail.code_matches?.some((m) => m.undone) && <Notice tone="warn">That was so when the case ended. A code match has been undone since, and its results were taken back.</Notice>}
              {confirmation.results.length > 0 && (
                <DataTable caption="Results checked in the record" columns={['Test', 'Lab sent', 'Record has', 'Match']}>
                  {confirmation.results.map((r, i) => (
                    <tr key={`${r.test}-${i}`}>
                      <td>{r.test}</td><td>{r.expected}</td><td>{r.found ?? 'Nothing'}</td>
                      <td className={r.ok ? 'text-green-800' : 'font-semibold text-red-800'}>{r.ok ? 'Yes' : 'No'}</td>
                    </tr>
                  ))}
                </DataTable>
              )}
            </div>
          )}
        </Panel>
      </div>

      <section aria-labelledby="steps-title" className="space-y-3">
        <h4 id="steps-title" className="text-lg font-semibold text-gray-900">Every step, in order</h4>
        {steps.length === 0
          ? <Notice tone="plain">No steps yet.</Notice>
          : <ol aria-labelledby="steps-title" className="space-y-3">{steps.map((s, i) => <StepItem key={s.n} step={s} number={i + 1} />)}</ol>}
      </section>

      {detail.notes_to_lab.length > 0 && (
        <Panel heading="h4" id="notes" title="Draft notes to the lab">
          <p className="mb-2 text-sm text-gray-700">Kept with the case. Never sent.</p>
          {detail.notes_to_lab.map((note, i) => (
            <p key={i} className="border-l-4 border-gray-300 pl-3 text-sm break-words whitespace-pre-wrap text-gray-900">{note}</p>
          ))}
        </Panel>
      )}

      <p className="text-sm text-gray-700">
        {count(detail.model_calls, 'call')} to the model, {count(detail.approvals, 'approval')} asked, {seconds(detail.seconds)} of work, cost {money(detail.cost_usd)}.
      </p>
    </>
  );
}
