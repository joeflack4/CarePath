// The box that follows the pointer on a chart. The same values are in the table below the chart.
export default function Tooltip({ x, y, width, children }) {
  return (
    <div
      className="pointer-events-none absolute z-10 w-44 rounded-md bg-gray-900 px-3 py-2 text-xs leading-5 text-white shadow-lg"
      style={{ left: Math.max(0, Math.min(x - 88, width - 176)), top: y > 90 ? y - 12 : y + 16, transform: y > 90 ? 'translateY(-100%)' : 'none' }}
    >
      {children}
    </div>
  );
}
