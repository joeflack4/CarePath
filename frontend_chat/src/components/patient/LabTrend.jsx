// One lab test over time, with its reference range shaded.
import { flagMark, formatTime, formatUnit, resultValue } from '../../services/format';
import { path, scale, ticks, usePointer, useWidth } from './chartTools';
import Tooltip from './Tooltip';

const HEIGHT = 240;
const MARGIN = { top: 16, right: 16, bottom: 28, left: 44 };
const DAY = 86400000;

function Mark({ x, y, result, active }) {
  const size = active ? 8 : 6.5;
  // Shape shows the direction as well as colour: up is high, down is low
  if (result.abnormal) {
    const tip = result.flag.startsWith('L') ? size : -size;
    return <path d={`M${x},${y + tip}L${x + size},${y - tip * 0.8}L${x - size},${y - tip * 0.8}Z`} fill="#b91c1c" stroke="#fff" strokeWidth="1.5" />;
  }
  return <circle cx={x} cy={y} r={active ? 6 : 4.5} fill="#2563eb" stroke="#fff" strokeWidth="2" />;
}

export default function LabTrend({ test }) {
  const [box, width] = useWidth();
  const results = test.results.filter((r) => r.value !== null);
  const times = results.map((r) => Date.parse(r.at));
  const { low = null, high = null } = results.at(-1) || {};
  const before = results.flatMap((r) => r.previous.filter((v) => typeof v === 'number'));
  const values = [...results.map((r) => r.value), ...before, ...(low === null ? [] : [low, high])];
  const spread = Math.max(...values) - Math.min(...values) || 1;
  const [bottom, top] = [Math.min(...values) - spread * 0.12, Math.max(...values) + spread * 0.12];
  const pad = Math.max((times.at(-1) - times[0]) * 0.04, times.length > 1 ? 0 : DAY);
  const x = scale([times[0] - pad, times.at(-1) + pad], [MARGIN.left, Math.max(width, 200) - MARGIN.right]);
  const y = scale([bottom, top], [HEIGHT - MARGIN.bottom, MARGIN.top]);
  const positions = results.map((r, i) => [x(times[i]), y(r.value)]);
  const [active, pointer] = usePointer(positions);

  if (!results.length) {
    return <p className="py-10 text-center text-sm text-gray-600">These results are text, so there is nothing to plot.</p>;
  }

  if (results.length === 1 && low === null) {
    return <p className="rounded-lg bg-gray-50 px-4 py-8 text-center text-sm text-gray-700">There is one result so far, so there is no trend to plot.</p>;
  }

  // One date label per day, as many as fit
  const days = [];
  for (let day = new Date(times[0]).setHours(12, 0, 0, 0); day <= times.at(-1) + pad; day += DAY) {
    if (x(day) > MARGIN.left + 16 && x(day) < width - MARGIN.right - 16) days.push(day);
  }
  const every = Math.ceil(days.length / Math.max(2, Math.floor(width / 80)));

  return (
    <div>
      <p className="flex flex-wrap gap-x-5 gap-y-1 text-xs text-gray-700">
        {low !== null && (
          <span><span aria-hidden="true" className="mr-1.5 inline-block h-3 w-5 bg-[#d5ebe5] align-[-2px]" />Reference range {low} to {high} {formatUnit(test.results.at(-1).unit)}</span>
        )}
        {results.some((r) => r.abnormal) && <span><span aria-hidden="true" className="text-red-700">▲▼</span> Outside the range</span>}
      </p>
    <div ref={box} className="relative" style={{ minHeight: HEIGHT }}>
      {width > 100 && (
        <svg
          width={width}
          height={HEIGHT}
          role="img"
          aria-label={`${test.name} over time, ${results.length} results. Triangles are outside the shaded reference range. The values are in the table below.`}
          className="block touch-pan-y"
          {...pointer}
        >
          {low !== null && (
            <rect x={MARGIN.left} width={width - MARGIN.left - MARGIN.right} y={y(high)} height={y(low) - y(high)} fill="#d5ebe5" />
          )}
          {ticks(bottom, top, 5).map((tick) => (
            <text key={tick} x={MARGIN.left - 8} y={y(tick) + 4} textAnchor="end" className="fill-gray-600 text-xs">{tick}</text>
          ))}
          {(days.length ? days.filter((_, i) => i % every === 0) : [times[0]]).map((day) => (
            <text key={day} x={x(day)} y={HEIGHT - 8} textAnchor="middle" className="fill-gray-600 text-xs">
              {new Date(day).toLocaleDateString('en-US', { month: 'short', day: 'numeric' })}
            </text>
          ))}
          <path d={path(positions)} fill="none" stroke="#2563eb" strokeWidth="2" strokeLinejoin="round" />
          {results.map((result, i) => {
            const old = result.previous.filter((v) => typeof v === 'number').at(-1);
            return old === undefined ? null : (
              <g key={`old-${result.id}`}>
                <line x1={positions[i][0]} x2={positions[i][0]} y1={y(old)} y2={positions[i][1]} stroke="#6b7280" strokeDasharray="3 3" />
                <circle cx={positions[i][0]} cy={y(old)} r="4.5" fill="#fff" stroke="#6b7280" strokeWidth="1.5" />
                <text x={positions[i][0] - 9} y={y(old) + 4} textAnchor="end" className="fill-gray-700 text-[11px]">{old} before correction</text>
              </g>
            );
          })}
          {results.map((result, i) => (
            <Mark key={result.id} x={positions[i][0]} y={positions[i][1]} result={result} active={i === active} />
          ))}
        </svg>
      )}
      {active !== null && (
        <Tooltip x={positions[active][0]} y={positions[active][1]} width={width}>
          <strong className="block text-sm">{flagMark(results[active])} {resultValue(results[active])}</strong>
          {results[active].flag_text || 'No range'}{results[active].corrected ? ', corrected' : ''}<br />
          {formatTime(results[active].at)}
        </Tooltip>
      )}
    </div>
    </div>
  );
}
