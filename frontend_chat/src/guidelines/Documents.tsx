// The documents that are searched: a list with a filter, and one document with its sections.
import { useCallback, useEffect, useState } from 'react';
import { Back, ErrorNote, Loading, Notice } from '../agents/ui';
import { linkButton } from '../components/patient/Panel';
import { formatDay } from '../services/format';
import { fetchDocument, fetchDocuments } from './api';
import { fieldClass, SourceBadge, SourceLink } from './bits';
import type { Document } from './types';
import { documentHref, documentsHref, sourceName, versionWords } from './words';

/** Load once for each `key`, with a way to try again */
function useLoaded<T>(load: () => Promise<T>) {
  const [round, setRound] = useState(0);
  const [state, setState] = useState<{ data: T | null; error: string | null }>({ data: null, error: null });
  useEffect(() => {
    let active = true;
    load()
      .then((data) => active && setState({ data, error: null }))
      .catch((error: Error) => active && setState({ data: null, error: error.message }));
    return () => { active = false; };
  }, [load, round]);
  const retry = () => {
    setState({ data: null, error: null });
    setRound((n) => n + 1);
  };
  return { ...state, retry };
}

function Failed({ error, onRetry }: { error: string; onRetry: () => void }) {
  return (
    <Notice tone="bad" role="alert">
      {error} <button type="button" className={linkButton} onClick={onRetry}>Try again</button>
    </Notice>
  );
}

const about = (d: Document) => `${versionWords(d.version)}${d.published ? ` · dated ${formatDay(d.published)}` : ''}`;
const number = (d: Document) => d.number && `${d.collection === 'coverage' ? 'NCD ' : ''}${d.number}`;
const matches = (d: Document, words: string[]) => {
  const text = [d.source, sourceName(d.source), number(d), d.title].join(' ').toLowerCase();
  return words.every((word) => text.includes(word));
};

export function DocumentList({ filter, onFilter }: { filter: string; onFilter: (filter: string) => void }) {
  const { data, error, retry } = useLoaded(fetchDocuments);
  if (error) return <Failed error={error} onRetry={retry} />;
  if (!data) return <Loading what="the documents" />;
  const words = filter.toLowerCase().split(/\s+/).filter(Boolean);
  const shown = data.documents.filter((d) => matches(d, words));
  return (
    <div className="space-y-3">
      <div>
        <label htmlFor="guide-filter" className="block font-semibold text-gray-900">Filter the documents</label>
        <input id="guide-filter" type="search" className={`${fieldClass} mt-1 max-w-md`} placeholder="Title, number or source" value={filter} onChange={(event) => onFilter(event.target.value)} />
      </div>
      <p role="status" className="text-sm text-gray-700">
        {words.length ? `${shown.length} of ${data.documents.length} documents` : `${data.counts.documents} documents, ${data.counts.passages} passages`}
      </p>
      {shown.length > 0 && (
        <ul aria-label="Documents" className="divide-y divide-gray-200 rounded-xl border border-gray-200 bg-white">
          {shown.map((d) => (
            <li key={d.id} className="px-4 py-3 wrap-break-word sm:px-5">
              <p className="flex flex-wrap items-center gap-2">
                <SourceBadge source={d.source} />
                {d.number && <span className="text-sm font-medium text-gray-700">{number(d)}</span>}
              </p>
              <p className="mt-1"><a className={`${linkButton} text-base!`} href={documentHref(d.id)}>{d.title}</a></p>
              <p className="text-sm text-gray-600">{about(d)}</p>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

export function DocumentPage({ id }: { id: string }) {
  const load = useCallback(() => fetchDocument(id), [id]);
  const { data: d, error, retry } = useLoaded(load);
  return (
    <div className="space-y-4">
      <Back href={documentsHref}>All documents</Back>
      {error && <ErrorNote error={new Error(error)} onRetry={retry} />}
      {!d && !error && <Loading what="the document" />}
      {d && (
        <article className="rounded-xl border border-gray-200 bg-white p-4 wrap-break-word sm:p-6">
          <p className="flex flex-wrap items-center gap-2">
            <SourceBadge source={d.source} />
            {d.number && <span className="text-sm font-medium text-gray-700">{number(d)}</span>}
          </p>
          <h3 className="mt-2 text-xl font-semibold text-gray-900">{d.title}</h3>
          <p className="mt-1 text-sm text-gray-600">{about(d)} · retrieved {formatDay(d.retrieved)}</p>
          <p className="mt-1"><SourceLink url={d.url}>Open at the source</SourceLink></p>
          {d.sections.map((section, index) => (
            <section key={index} className="mt-5 max-w-prose">
              <h4 className="font-semibold text-gray-900">{section.heading}</h4>
              <p className="mt-1 text-sm whitespace-pre-line text-gray-900">{section.text}</p>
            </section>
          ))}
        </article>
      )}
    </div>
  );
}
