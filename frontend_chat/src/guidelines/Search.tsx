// The passages for some words, without a language model.
import { useState, type FormEvent } from 'react';
import { Notice } from '../agents/ui';
import { primaryButton } from '../components/patient/Panel';
import { search } from './api';
import { fieldClass, PassageCard } from './bits';
import type { Collection, Passage } from './types';

const CHOICES: { value: '' | Collection; label: string }[] = [
  { value: '', label: 'All' },
  { value: 'guideline', label: 'Guidelines' },
  { value: 'coverage', label: 'Coverage' },
];

export default function Search() {
  const [words, setWords] = useState('');
  const [collection, setCollection] = useState<'' | Collection>('');
  const [waiting, setWaiting] = useState(false);
  const [result, setResult] = useState<{ round: number; passages: Passage[] } | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (waiting || words.trim().length < 3) return;
    setWaiting(true);
    setError(null);
    try {
      const { passages } = await search(words.trim(), collection || undefined);
      setResult((old) => ({ round: (old?.round ?? 0) + 1, passages }));
    } catch (caught) {
      setResult(null);
      setError((caught as Error).message);
    }
    setWaiting(false);
  }

  const found = result?.passages.length;
  const status = waiting
    ? 'Searching. This can take up to half a minute if the service was asleep.'
    : found === undefined ? '' : found === 0 ? 'No passage was found for these words.' : `${found} passage${found === 1 ? '' : 's'} found.`;

  return (
    <div className="space-y-4">
      <form onSubmit={(event) => void submit(event)} className="space-y-3 rounded-xl border border-gray-200 bg-white p-4 sm:p-5">
        <label htmlFor="guide-words" className="block font-semibold text-gray-900">Words to search for</label>
        <input id="guide-words" type="search" className={fieldClass} minLength={3} maxLength={500} required value={words} onChange={(event) => setWords(event.target.value)} />
        <fieldset>
          <legend className="text-sm font-medium text-gray-700">Where to search</legend>
          <div className="mt-1 flex flex-wrap gap-x-5 gap-y-1">
            {CHOICES.map((choice) => (
              <label key={choice.value} className="flex items-center gap-2 py-1 text-sm text-gray-900">
                <input type="radio" name="guide-collection" className="size-4" checked={collection === choice.value} onChange={() => setCollection(choice.value)} />
                {choice.label}
              </label>
            ))}
          </div>
        </fieldset>
        <button type="submit" className={primaryButton} disabled={waiting}>Search</button>
        <p className="text-sm text-gray-600">No language model is used here: the passages are shown as they are.</p>
      </form>
      <p role="status" className="text-sm text-gray-700 empty:sr-only">{status}</p>
      {error && <Notice tone="bad" role="alert">{error}</Notice>}
      {result && !waiting && (
        <ol aria-label="Passages found" className="space-y-3">
          {result.passages.map((p) => <PassageCard key={`${result.round}-${p.id}`} passage={p} id={`guide-found-${p.n}`} />)}
        </ol>
      )}
    </div>
  );
}
