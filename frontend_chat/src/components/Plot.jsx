// Axes, grid and a tooltip for a line chart. It's drawn at its real size, so the text stays readable on a phone.
import { useEffect, useRef, useState } from 'react';

const MARGIN = { top: 12, right: 32, bottom: 40, left: 48 };

// Round numbers that cover the range, about `count` of them
function ticks([low, high], count = 6) {
  const rough = (high - low) / count;
  const power = 10 ** Math.floor(Math.log10(rough));
  const step = [1, 2, 5, 10].map((n) => n * power).find((n) => n >= rough);
  const first = Math.ceil(low / step);
  return Array.from({ length: Math.floor(high / step) - first + 1 }, (_, i) => Number(((first + i) * step).toFixed(6)));
}

/**
 * @param {string} label - What the chart shows, for screen readers
 * @param {number[]} xDomain, yDomain - Lowest and highest value on each axis
 * @param {{value: number, label: string}[]} xTicks
 * @param {string} xTitle, yTitle
 * @param {{x: number, y: number, title: string, detail: string}[]} points - Points that have a tooltip
 * @param {Function} children - Draws the marks: ({x, y, left, right}) => SVG, where x() and y() give positions
 */
export default function Plot({ label, xDomain, yDomain, xTicks, xTitle, yTitle, points, height = 360, children }) {
  const box = useRef(null);
  const [width, setWidth] = useState(720);
  const [active, setActive] = useState(null);

  useEffect(() => {
    const observer = new ResizeObserver(([entry]) => setWidth((width) => entry.contentRect.width || width));
    observer.observe(box.current);
    return () => observer.disconnect();
  }, []);

  const [left, right, bottom] = [MARGIN.left, width - MARGIN.right, height - MARGIN.bottom];
  const x = (value) => left + ((value - xDomain[0]) / (xDomain[1] - xDomain[0])) * (right - left);
  const y = (value) => bottom - ((value - yDomain[0]) / (yDomain[1] - yDomain[0])) * (bottom - MARGIN.top);
  const shown = points.includes(active) ? active : null;

  function showNearest(event) {
    const { left: edge, top } = box.current.getBoundingClientRect();
    const distance = (point) => Math.hypot(x(point.x) - (event.clientX - edge), (y(point.y) - (event.clientY - top)) / 4);
    setActive(points.reduce((best, point) => (!best || distance(point) < distance(best) ? point : best), null));
  }

  return (
    <div ref={box} className="relative" onPointerMove={showNearest} onPointerDown={showNearest} onPointerLeave={() => setActive(null)}>
      <svg width={width} height={height} role="img" aria-label={label} className="block text-xs">
        {ticks(yDomain).map((tick) => (
          <g key={tick}>
            <line x1={left} x2={right} y1={y(tick)} y2={y(tick)} className="stroke-gray-200" />
            <text x={left - 8} y={y(tick) + 4} textAnchor="end" className="fill-gray-500">{tick}</text>
          </g>
        ))}
        {xTicks.map((tick) => (
          <text key={tick.value} x={x(tick.value)} y={bottom + 16} textAnchor="middle" className="fill-gray-500">{tick.label}</text>
        ))}
        <text x={(left + right) / 2} y={height - 4} textAnchor="middle" className="fill-gray-600">{xTitle}</text>
        <text transform={`translate(12 ${(MARGIN.top + bottom) / 2}) rotate(-90)`} textAnchor="middle" className="fill-gray-600">{yTitle}</text>
        {shown && <line x1={x(shown.x)} x2={x(shown.x)} y1={MARGIN.top} y2={bottom} className="stroke-gray-400" />}
        {children({ x, y, left, right })}
      </svg>
      {shown && (
        <div
          className="absolute pointer-events-none bg-white border border-gray-300 rounded shadow px-2 py-1 text-xs whitespace-nowrap"
          style={{
            top: Math.max(0, y(shown.y) - 52),
            ...(x(shown.x) < width / 2 ? { left: x(shown.x) + 10 } : { right: width - x(shown.x) + 10 }),
          }}
        >
          <p className="font-semibold text-gray-900">{shown.title}</p>
          <p className="text-gray-600">{shown.detail}</p>
        </div>
      )}
    </div>
  );
}

// A line through [x, y] positions
export function Line({ positions, className, strokeWidth }) {
  const points = positions.map((position) => position.join(',')).join(' ');
  return <polyline points={points} fill="none" className={className} strokeWidth={strokeWidth} strokeLinejoin="round" />;
}
