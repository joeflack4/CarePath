// Every measure of one experiment over time: one point for each run that counts, one line for each measure.
import { useState, type KeyboardEvent, type PointerEvent } from 'react';
import { linkButton } from '../components/patient/Panel';
import Against from './Against';
import { changes, drawable, RANGES, span, within, type RangeId } from './chartData';
import { path, scale, ticks, useWidth } from './drawing';
import { percent } from './experimentFormat';
import { count, day, time } from './format';
import { experimentRunHref } from './route';
import { targetsOf, type TargetsById } from './targets';
import type { Experiment, ExperimentRun, Measure } from './types';
import { DataTable, Notice, Panel } from './ui';

const HEIGHT = 260;
const MARGIN = { top: 28, right: 14, bottom: 28, left: 42 };

// Each measure keeps its colour, shape and dashes, whichever are switched off. Colours in a checked order
const STYLES = [
  { colour: '#257de0', dash: '', shape: 'M-4,0a4,4 0 1,0 8,0a4,4 0 1,0 -8,0Z' },
  { colour: '#f47230', dash: '7 3', shape: 'M-3.8,-3.8H3.8V3.8H-3.8Z' },
  { colour: '#00b894', dash: '2 3', shape: 'M0,-5L4.8,3.6H-4.8Z' },
  { colour: '#f2a600', dash: '9 3 2 3', shape: 'M0,-5L5,0L0,5L-5,0Z' },
  { colour: '#ee7fac', dash: '12 4', shape: 'M0,5L4.8,-3.6H-4.8Z' },
  { colour: '#008a17', dash: '4 2', shape: 'M-1.6,-5H1.6V-1.6H5V1.6H1.6V5H-1.6V1.6H-5V-1.6H-1.6Z' },
  { colour: '#6a4ce2', dash: '2 2 7 2', shape: 'M-5,-3L-3,-5L0,-2L3,-5L5,-3L2,0L5,3L3,5L0,2L-3,5L-5,3L-2,0Z' },
  { colour: '#ec4647', dash: '14 3 3 3', shape: 'M0,-5.5L1.6,-1.7L5.5,-1.7L2.4,1L3.5,5L0,2.6L-3.5,5L-2.4,1L-5.5,-1.7L-1.6,-1.7Z' },
];
const style = (i: number) => STYLES[i] ?? { colour: '#4b5563', dash: '1 4', shape: STYLES[0].shape };

const numbers = (m: Measure): string =>
  m.rate === null || m.low === null || m.high === null
    ? 'nothing to count'
    : `${m.successes} of ${m.successes + m.failures} (${percent(m.rate)}, likely ${percent(m.low)} to ${percent(m.high)})`;

function Key({ index }: { index: number }) {
  const { colour, dash, shape } = style(index);
  return (
    <svg width="30" height="12" aria-hidden="true" className="shrink-0">
      <line x1="0" x2="30" y1="6" y2="6" stroke={colour} strokeWidth="2" strokeDasharray={dash} />
      <path d={shape} transform="translate(15 6)" fill={colour} />
    </svg>
  );
}

function Choices<T extends string>({ label, choices, value, onChange }: {
  label: string; choices: readonly { id: T; label: string }[]; value: T; onChange: (id: T) => void;
}) {
  return (
    <div role="group" aria-label={label} className="flex flex-wrap gap-2">
      {choices.map((c) => (
        <button
          key={c.id}
          type="button"
          aria-pressed={c.id === value}
          onClick={() => onChange(c.id)}
          className={`rounded-full border px-3 py-1 text-sm focus-visible:outline-3 focus-visible:outline-offset-2 focus-visible:outline-blue-300 ${
            c.id === value ? 'border-blue-600 bg-blue-50 font-semibold text-blue-900' : 'border-gray-300 bg-white text-gray-800 hover:bg-gray-50'
          }`}
        >
          {c.label}
        </button>
      ))}
    </div>
  );
}

/** One run at a time is picked out, by pointer or arrow keys. Its numbers are under the chart */
function Plot({ runs, shown, domain, title, targets }: {
  runs: ExperimentRun[]; shown: { id: string; index: number }[]; domain: [number, number]; title: string; targets: TargetsById;
}) {
  const [box, width] = useWidth();
  const [picked, setPicked] = useState<string | null>(null);
  const active = Math.max(0, picked && runs.some((r) => r.id === picked) ? runs.findIndex((r) => r.id === picked) : runs.length - 1);
  const run = runs[active];

  const of = (r: ExperimentRun, id: string) => r.measures.find((m) => m.id === id);
  const lows = runs.flatMap((r) => shown.map((s) => of(r, s.id)?.low)).filter((v): v is number => typeof v === 'number');
  // The acceptable value is drawn only for a measure shown alone: several lines of them couldn't be told apart
  const alone = shown.length === 1 ? targets[shown[0].id] : undefined;
  const bottom = Math.max(0, Math.min(0.8, Math.floor((Math.min(1, ...lows, alone?.acceptable ?? 1) - 0.02) * 5) / 5));
  const x = scale(domain, [MARGIN.left + 8, Math.max(width, 240) - MARGIN.right - 8]);
  const y = scale([bottom, 1], [HEIGHT - MARGIN.bottom, MARGIN.top]);
  const at = runs.map((r) => x(Date.parse(r.started_at)));
  // Equal rates would hide each other, so each measure sits a little to the side
  const dodge = (k: number) => (k - (shown.length - 1) / 2) * 4;

  // Changes close together share a number, so the numbers don't cover each other
  const marks: { x: number; notes: string[] }[] = [];
  runs.slice(1).forEach((after, i) => {
    const found = changes(runs[i], after);
    if (!found.length) return;
    const middle = (at[i] + at[i + 1]) / 2;
    const note = `Between ${time(runs[i].started_at)} and ${time(after.started_at)}: ${found.join(', ')}.`;
    const last = marks[marks.length - 1];
    if (last && middle - last.x < 20) last.notes.push(note);
    else marks.push({ x: middle, notes: [note] });
  });

  // Over a few days the labels have the hour too, and the minutes when they are under an hour apart. So fewer of them fit
  const short = domain[1] - domain[0] < 6 * 86400000;
  const times = Math.max(2, Math.min(6, Math.floor(width / (short ? 150 : 100))));
  const step = (domain[1] - domain[0]) / times;
  const date = (value: number) => new Date(value).toLocaleString('en-US', short
    ? { month: 'short', day: 'numeric', hour: 'numeric', ...(step < 3600000 ? { minute: '2-digit' } : {}) }
    : { month: 'short', day: 'numeric', ...(domain[1] - domain[0] > 300 * 86400000 ? { year: '2-digit' } : {}) });
  // Never the same label twice, such as when everything lies within a minute
  const dates = Array.from({ length: times }, (_, i) => domain[0] + (i + 0.5) * step)
    .filter((value, i, all) => i === 0 || date(value) !== date(all[i - 1]));

  const nearest = (event: PointerEvent<SVGSVGElement>) => {
    const from = event.clientX - event.currentTarget.getBoundingClientRect().left;
    return at.reduce((best, value, i) => (Math.abs(value - from) < Math.abs(at[best] - from) ? i : best), 0);
  };
  const open = (i: number) => { window.location.assign(experimentRunHref(runs[i].id)); };
  const keys = (event: KeyboardEvent) => {
    const step = { ArrowLeft: -1, ArrowRight: 1 }[event.key as 'ArrowLeft' | 'ArrowRight'];
    if (step) setPicked(runs[Math.min(runs.length - 1, Math.max(0, active + step))].id);
    else if (event.key === 'Enter') open(active);
    else return;
    event.preventDefault();
  };

  return (
    <>
      <div
        ref={box}
        tabIndex={0}
        role="group"
        aria-label={`${title} over time, ${count(runs.length, 'run')}. Left and right arrows choose a run, Enter opens it. The numbers are also in a table below.`}
        onKeyDown={keys}
        className="rounded-lg focus-visible:outline-3 focus-visible:outline-offset-2 focus-visible:outline-blue-300"
        style={{ minHeight: HEIGHT }}
      >
        {width > 100 && (
          <svg
            width={width}
            height={HEIGHT}
            aria-hidden="true"
            data-testid="experiment-chart"
            className="block cursor-pointer touch-pan-y"
            onPointerMove={(e) => e.pointerType === 'mouse' && setPicked(runs[nearest(e)].id)}
            // A finger first picks a run, to read its numbers. A mouse has read them already, so it opens the run
            onPointerUp={(e) => (e.pointerType === 'mouse' ? e.button === 0 && open(nearest(e)) : setPicked(runs[nearest(e)].id))}
          >
            {ticks(bottom, 1, 4).map((tick) => (
              <g key={tick}>
                <line x1={MARGIN.left} x2={width - MARGIN.right} y1={y(tick)} y2={y(tick)} stroke="#e5e7eb" />
                <text x={MARGIN.left - 8} y={y(tick) + 4} textAnchor="end" className="fill-gray-600 text-xs">{percent(tick)}</text>
              </g>
            ))}
            {alone && (
              <g data-testid="acceptable">
                <line x1={MARGIN.left} x2={width - MARGIN.right} y1={y(alone.acceptable)} y2={y(alone.acceptable)} stroke="#111827" strokeWidth="1" />
                <text x={MARGIN.left + 4} y={y(alone.acceptable) + 13} className="fill-gray-800 text-[11px]">
                  {alone.proposed ? 'Proposed acceptable' : 'Acceptable'} {percent(alone.acceptable)}
                </text>
              </g>
            )}
            {dates.map((value) => (
              <text key={value} data-testid="date" x={x(value)} y={HEIGHT - 8} textAnchor="middle" className="fill-gray-600 text-xs">{date(value)}</text>
            ))}
            {marks.map((mark, i) => (
              <g key={mark.x} data-testid="change-mark">
                <line x1={mark.x} x2={mark.x} y1={MARGIN.top - 6} y2={HEIGHT - MARGIN.bottom} stroke="#6b7280" strokeDasharray="3 3" />
                <circle cx={mark.x} cy={10} r="8" fill="#fff" stroke="#6b7280" />
                <text x={mark.x} y={14} textAnchor="middle" className="fill-gray-800 text-[11px] font-semibold">{i + 1}</text>
              </g>
            ))}
            <line x1={at[active]} x2={at[active]} y1={MARGIN.top} y2={HEIGHT - MARGIN.bottom} stroke="#9ca3af" />
            {shown.map(({ id, index }, k) => {
              const { colour, dash, shape } = style(index);
              // A line goes on only to the next run of the same series that has something to count
              const lines: [number, number][][] = [];
              let joined = false;
              runs.forEach((r, i) => {
                const rate = of(r, id)?.rate;
                if (rate === null || rate === undefined) { joined = false; return; }
                if (!joined || r.series !== runs[i - 1].series) lines.push([]);
                lines[lines.length - 1].push([at[i] + dodge(k), y(rate)]);
                joined = true;
              });
              return (
                <g key={id} data-measure={id}>
                  {lines.filter((points) => points.length > 1).map((points) => (
                    <path key={points[0][0]} data-testid="line" d={path(points)} fill="none" stroke={colour} strokeWidth="2" strokeDasharray={dash} />
                  ))}
                  {runs.map((r, i) => {
                    const m = of(r, id);
                    if (!m || m.rate === null || m.low === null || m.high === null) return null;
                    const px = at[i] + dodge(k);
                    return (
                      <g key={r.id}>
                        {(i === active || shown.length === 1) && (
                          <path data-testid="range" d={`M${px},${y(m.low)}V${y(m.high)}M${px - 3},${y(m.low)}h6M${px - 3},${y(m.high)}h6`} stroke={colour} strokeWidth="1.5" />
                        )}
                        <path data-testid="point" d={shape} transform={`translate(${px} ${y(m.rate)})${i === active ? ' scale(1.35)' : ''}`} fill={colour} stroke="#fff" strokeWidth="1" />
                      </g>
                    );
                  })}
                </g>
              );
            })}
          </svg>
        )}
      </div>

      <div role="status" aria-label="The chosen run" className="mt-2 rounded-lg bg-gray-50 px-4 py-3 text-sm">
        <p>
          <strong className="text-gray-900">{time(run.started_at)}</strong>
          {!run.real_model && ' (mock run)'}
          {' · '}
          <a className={linkButton} href={experimentRunHref(run.id)}>Open this run</a>
        </p>
        <ul className="mt-1 space-y-1">
          {shown.map(({ id, index }) => {
            const m = of(run, id);
            return (
              <li key={id} className="flex items-start gap-2">
                <span className="mt-1"><Key index={index} /></span>
                <span className="tabular-nums text-gray-800">
                  {m?.title ?? id}: {m ? numbers(m) : 'not measured'}
                  {m && <Against run={run} measure={m} targets={targets[id]} />}
                </span>
              </li>
            );
          })}
        </ul>
      </div>

      {marks.length > 0 && (
        <div className="mt-3 text-sm text-gray-700">
          <h4 className="font-semibold text-gray-900">What changed</h4>
          <ol aria-label="What changed" className="list-decimal pl-5">
            {marks.map((mark) => <li key={mark.x} className="break-words">{mark.notes.join(' ')}</li>)}
          </ol>
        </div>
      )}
    </>
  );
}

export default function ExperimentChart({ experiment, runs }: { experiment: Experiment; runs: ExperimentRun[] }) {
  // The questions kept aside come first: they say how good the chat is. Parts are never put together
  const parts = [...experiment.parts].sort((a, b) => Number(a.purpose === 'improve') - Number(b.purpose === 'improve'));
  const [partId, setPart] = useState(parts[0]?.id ?? '');
  const [range, setRange] = useState<RangeId>('all');
  const [off, setOff] = useState<string[]>([]);
  const [now] = useState(() => Date.now());

  const part = parts.find((p) => p.id === partId) ?? parts[0];
  const found = drawable(runs, part?.id ?? '');
  const listed = within(found.runs, range, now);
  const shown = experiment.measures.map((m, index) => ({ ...m, index })).filter((m) => !off.includes(m.id));
  const latest = found.runs[found.runs.length - 1];
  const targets = targetsOf(experiment.measures);

  return (
    <Panel heading="h3" id="over-time" title="Over time">
      <div className="space-y-3">
        {parts.length > 1 && <Choices label="Which questions" choices={parts.map((p) => ({ id: p.id, label: p.title }))} value={part.id} onChange={setPart} />}
        {part?.purpose === 'improve' && (
          <p className="text-sm text-gray-700">These questions are used while changing the chat, so their numbers look better than they are.</p>
        )}
        {found.mock && <Notice tone="warn">These are mock runs: a script answered, so they say nothing about a real model.</Notice>}
        {!latest
          ? <p className="text-sm text-gray-700">No run of these questions counts yet, so there is nothing to draw.</p>
          : (
            <>
              <Choices label="Time" choices={RANGES} value={range} onChange={setRange} />
              <fieldset className="flex flex-wrap gap-x-5 gap-y-2">
                <legend className="sr-only">Lines to show</legend>
                {experiment.measures.map((m, index) => (
                  <label key={m.id} className="flex items-center gap-2 text-sm text-gray-800">
                    <input
                      type="checkbox"
                      checked={!off.includes(m.id)}
                      onChange={() => setOff(off.includes(m.id) ? off.filter((id) => id !== m.id) : [...off, m.id])}
                    />
                    <Key index={index} />
                    {m.title}
                  </label>
                ))}
              </fieldset>
              {listed.length === 0
                ? <p className="py-8 text-center text-sm text-gray-700">No run in this time counts. The latest one that does was on {day(latest.started_at)}.</p>
                : shown.length === 0
                  ? <p className="py-8 text-center text-sm text-gray-700">Every line is switched off.</p>
                  : <Plot runs={listed} shown={shown} domain={span(listed, range, now)} title={experiment.title} targets={targets} />}
              {listed.length === 1 && <p className="text-sm text-gray-700">There is one run so far in this time, so there is no trend yet.</p>}
              {listed.length > 0 && shown.length > 0 && (
                <details>
                  <summary className="cursor-pointer text-sm font-medium text-gray-800">The numbers as a table</summary>
                  <div className="mt-2">
                    <DataTable caption="Rates over time" columns={['Run', 'Measure', 'Result']}>
                      {[...listed].reverse().map((r) => shown.map((s, i) => {
                        const m = r.measures.find((found_) => found_.id === s.id);
                        return (
                          <tr key={`${r.id}/${s.id}`}>
                            {i === 0 && (
                              <th scope="rowgroup" rowSpan={shown.length} className="py-2 pr-4 text-left align-top font-normal">
                                <a className={linkButton} href={experimentRunHref(r.id)}>{time(r.started_at)}</a>
                              </th>
                            )}
                            <td>{s.title}</td>
                            <td className="tabular-nums">
                              {m ? numbers(m) : 'not measured'}
                              {m && <Against run={r} measure={m} targets={targets[s.id]} />}
                            </td>
                          </tr>
                        );
                      }))}
                    </DataTable>
                  </div>
                </details>
              )}
            </>
          )}
        <p className="text-sm text-gray-600">
          Each point is one run. Runs are never added together.
          {found.notCounted > 0 && ` Not drawn: ${count(found.notCounted, 'run')} that ${found.notCounted === 1 ? 'doesn’t' : 'don’t'} count.`}
          {found.mockLeftOut > 0 && ` Also left out: ${count(found.mockLeftOut, 'mock run')}.`}
        </p>
      </div>
    </Panel>
  );
}
