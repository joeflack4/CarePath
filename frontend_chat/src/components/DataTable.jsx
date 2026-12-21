// A captioned table that scrolls sideways when it doesn't fit

/**
 * @param {string} caption
 * @param {string[]} columns
 * @param {{key: string|number, cells: Array}[]} rows
 */
export default function DataTable({ caption, columns, rows }) {
  return (
    <div className="overflow-x-auto shadow ring-1 ring-black/5 rounded-lg" tabIndex={0} role="region" aria-label={caption}>
      <table className="min-w-full divide-y divide-gray-300">
        <caption className="px-4 py-3 text-left text-sm font-medium text-gray-900 bg-white">{caption}</caption>
        <thead className="bg-gray-50">
          <tr>
            {columns.map((column) => (
              <th key={column} scope="col" className="px-3 sm:px-4 py-2 text-left text-xs font-medium text-gray-500 uppercase tracking-wider">
                {column}
              </th>
            ))}
          </tr>
        </thead>
        <tbody className="bg-white divide-y divide-gray-200">
          {rows.map((row) => (
            <tr key={row.key}>
              {row.cells.map((cell, i) => (
                <td key={columns[i]} className="px-3 sm:px-4 py-2 text-sm text-gray-900 whitespace-nowrap tabular-nums">{cell}</td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
