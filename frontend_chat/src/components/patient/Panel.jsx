// A titled card on a page. `heading` is its level, for pages that have a title of their own.
export default function Panel({ id, title, action, children, className = '', heading = 'h2' }) {
  const Heading = heading;
  return (
    <section id={id} aria-labelledby={`${id}-title`} className={`min-w-0 scroll-mt-4 rounded-xl border border-gray-200 bg-white p-5 ${className}`}>
      <div className="mb-4 flex flex-wrap items-center justify-between gap-x-4 gap-y-2">
        <Heading id={`${id}-title`} className="text-lg font-semibold text-gray-900">{title}</Heading>
        {action}
      </div>
      {children}
    </section>
  );
}

export const primaryButton = 'inline-flex items-center justify-center rounded-lg bg-blue-600 px-4 py-2 text-sm font-medium text-white transition-colors hover:bg-blue-700 focus-visible:outline-3 focus-visible:outline-offset-2 focus-visible:outline-blue-300 disabled:cursor-not-allowed disabled:opacity-60';
export const plainButton = 'inline-flex items-center justify-center rounded-lg border border-gray-300 bg-white px-4 py-2 text-sm font-medium text-gray-800 transition-colors hover:bg-gray-50 focus-visible:outline-3 focus-visible:outline-offset-2 focus-visible:outline-blue-300 disabled:cursor-not-allowed disabled:opacity-60';
export const linkButton = 'rounded text-sm font-medium text-blue-700 underline-offset-2 hover:underline focus-visible:outline-3 focus-visible:outline-offset-2 focus-visible:outline-blue-300';
