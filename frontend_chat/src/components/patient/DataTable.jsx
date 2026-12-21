// A plain table that scrolls sideways inside its card on a phone.
export default function DataTable({ caption, columns, children }) {
  return (
    <div className="overflow-x-auto" tabIndex={0} role="region" aria-label={caption}>
      <table className="w-full text-left text-sm">
        <caption className="sr-only">{caption}</caption>
        <thead>
          <tr className="border-b border-gray-300">
            {columns.map((column) => <th key={column} scope="col" className="py-2 pr-4 font-medium text-gray-600">{column}</th>)}
          </tr>
        </thead>
        <tbody className="divide-y divide-gray-100 text-gray-900 [&_td]:py-2 [&_td]:pr-4 [&_td]:align-top">{children}</tbody>
      </table>
    </div>
  );
}
