import { useState, type ReactNode, type Ref } from 'react';
import { Badge } from '../agents/ui';
import { linkButton } from '../components/patient/Panel';
import { formatDay } from '../services/format';
import type { Passage, Source } from './types';
import { safeUrl, sourceName, versionWords } from './words';

export const fieldClass = 'w-full rounded-lg border border-gray-300 bg-white px-3 py-2 text-base text-gray-900 focus-visible:outline-3 focus-visible:outline-offset-1 focus-visible:outline-blue-300';

export function SourceBadge({ source }: { source: Source }) {
  return <Badge tone={source === 'CMS' ? 'info' : source === 'CDC' ? 'good' : 'warn'}>{sourceName(source)}</Badge>;
}

/** A link to the document at its source, or words where the address isn't one of the known sites */
export function SourceLink({ url, children }: { url: string; children: ReactNode }) {
  const safe = safeUrl(url);
  if (!safe) return <span className="text-sm text-gray-600">No link to the source</span>;
  return (
    <a className={linkButton} href={safe} target="_blank" rel="noopener noreferrer">
      {children}<span aria-hidden="true"> ↗</span><span className="sr-only"> (opens in a new tab)</span>
    </a>
  );
}

const LONG = 420; // Characters. A longer passage is folded

/** One passage. Its text is only ever shown as text */
export function PassageCard({ passage: p, id, chosen, cardRef }: {
  passage: Passage; id: string; chosen?: boolean; cardRef?: Ref<HTMLLIElement>;
}) {
  const [open, setOpen] = useState(false);
  const long = p.text.length > LONG;
  return (
    <li
      id={id}
      ref={cardRef}
      tabIndex={-1}
      aria-labelledby={`${id}-title`}
      data-chosen={chosen || undefined}
      className={`min-w-0 scroll-mt-4 rounded-xl border p-4 wrap-break-word outline-none focus-visible:outline-3 focus-visible:outline-blue-300 sm:p-5 ${
        chosen ? 'border-blue-600 bg-blue-50 ring-2 ring-blue-600' : 'border-gray-200 bg-white'
      }`}
    >
      <div className="flex flex-wrap items-center gap-2">
        <span className="inline-flex size-7 items-center justify-center rounded-full bg-gray-900 text-sm font-semibold text-white">
          <span className="sr-only">Passage </span>{p.n}
        </span>
        <SourceBadge source={p.source} />
        {p.number && <span className="text-sm font-medium text-gray-700">{p.collection === 'coverage' ? 'NCD ' : ''}{p.number}</span>}
      </div>
      <h4 id={`${id}-title`} className="mt-2 font-semibold text-gray-900">{p.title}</h4>
      {p.section && <p className="text-sm text-gray-700">{p.section}</p>}
      <p className="mt-2 text-sm whitespace-pre-line text-gray-900">{long && !open ? `${p.text.slice(0, LONG).replace(/\s+\S*$/, '')} …` : p.text}</p>
      {long && (
        <button type="button" className={`${linkButton} mt-1`} aria-expanded={open} onClick={() => setOpen(!open)}>
          {open ? 'Show less' : 'Show the whole passage'}
        </button>
      )}
      <p className="mt-3 text-sm text-gray-600">
        {versionWords(p.version)}{p.published && ` · dated ${formatDay(p.published)}`} · retrieved {formatDay(p.retrieved)}
      </p>
      <p className="mt-1"><SourceLink url={p.url}>Open at the source</SourceLink></p>
    </li>
  );
}
