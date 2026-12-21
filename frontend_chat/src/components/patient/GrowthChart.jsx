// A child's measurements over the CDC percentile curves.
import { formatDay, formatPercentile, formatUnit } from '../../services/format';
import { path, scale, ticks, usePointer, useWidth } from './chartTools';
import Tooltip from './Tooltip';

const MARGIN = { top: 12, right: 40, bottom: 44, left: 48 };

export default function GrowthChart({ measure, ages, large }) {
  const [box, width] = useWidth();
  const height = large && width > 600 ? 540 : 380;
  const readings = measure.readings.filter((r) => r.percentile !== null);
  const values = [...measure.curves.flatMap((c) => c.points.map((p) => p[1])), ...readings.map((r) => r.value)];
  const [low, high] = [Math.min(...values) * 0.97, Math.max(...values) * 1.02];
  const x = scale(ages, [MARGIN.left, Math.max(width, 200) - MARGIN.right]);
  const y = scale([low, high], [height - MARGIN.bottom, MARGIN.top]);
  const positions = readings.map((r) => [x(r.age), y(r.value)]);
  const [active, pointer] = usePointer(positions);
  const unit = formatUnit(measure.unit);
  const years = ticks(ages[0], ages[1], width < 420 ? 5 : 9);

  return (
    <div ref={box} className="relative" style={{ minHeight: height }}>
      {width > 100 && (
        <svg
          width={width}
          height={height}
          role="img"
          aria-label={`${measure.name} by age, with ${readings.length} measurements over the 3rd to 97th percentile curves. The values are in the table below.`}
          className="block touch-pan-y"
          {...pointer}
        >
          {ticks(low, high, 6).map((tick) => (
            <g key={tick}>
              <line x1={MARGIN.left} x2={width - MARGIN.right} y1={y(tick)} y2={y(tick)} stroke="#f3f4f6" />
              <text x={MARGIN.left - 8} y={y(tick) + 4} textAnchor="end" className="fill-gray-600 text-xs">{tick}</text>
            </g>
          ))}
          {years.map((tick) => (
            <text key={tick} x={x(tick)} y={height - MARGIN.bottom + 18} textAnchor="middle" className="fill-gray-600 text-xs">{tick}</text>
          ))}
          <text x={(MARGIN.left + width - MARGIN.right) / 2} y={height - 6} textAnchor="middle" className="fill-gray-700 text-xs">
            Age in years
          </text>
          <text transform={`translate(12 ${height / 2}) rotate(-90)`} textAnchor="middle" className="fill-gray-700 text-xs">
            {measure.name} ({unit})
          </text>
          {measure.curves.map((curve) => {
            const points = curve.points.map(([age, value]) => [x(age), y(value)]);
            const middle = curve.percentile === 50;
            return (
              <g key={curve.percentile}>
                <path d={path(points)} fill="none" stroke={middle ? '#6b7280' : '#c4c9d1'} strokeWidth={middle ? 1.5 : 1} />
                <text x={width - MARGIN.right + 6} y={points.at(-1)[1] + 4} className="fill-gray-600 text-[11px]">
                  {curve.percentile}{middle ? 'th' : ''}
                </text>
              </g>
            );
          })}
          <path d={path(positions)} fill="none" stroke="#2563eb" strokeWidth="2" strokeLinejoin="round" />
          {positions.map(([cx, cy], i) => (
            <circle key={readings[i].id} cx={cx} cy={cy} r={i === active ? 6 : 4.5} fill="#2563eb" stroke="#fff" strokeWidth="2" />
          ))}
        </svg>
      )}
      {active !== null && (
        <Tooltip x={positions[active][0]} y={positions[active][1]} width={width}>
          <strong className="block text-sm">{readings[active].value} {unit}</strong>
          {formatPercentile(readings[active].percentile)}<br />
          {formatDay(readings[active].date)}, age {readings[active].age.toFixed(1)}
        </Tooltip>
      )}
    </div>
  );
}
