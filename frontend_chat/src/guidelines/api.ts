// The calls to /guidelines. The app passes them on to the guideline search.
import { featureUrl, request } from '../services/api';
import type { Answer, Collection, Document, FullDocument, Key, Passage } from './types';

// The app gives a service that was asleep 60 s, so no answer comes long after that
const GIVE_UP_MS = 75_000;

async function call<T>(path: string, params?: Record<string, string | number | undefined>, options?: { method?: string; json?: unknown }) {
  return (await request(featureUrl(`/guidelines${path}`, params), { giveUpAfter: GIVE_UP_MS, ...options })) as T;
}

export const askQuestion = (question: string) => call<Answer>('/ask', undefined, { method: 'POST', json: { question } });
export const search = (q: string, collection?: Collection) =>
  call<{ passages: Passage[] }>('/search', { q, collection, limit: 8 });
export const fetchDocuments = () => call<{ documents: Document[]; counts: { documents: number; passages: number } }>('/documents');
export const fetchDocument = (id: string) => call<FullDocument>(`/documents/${encodeURIComponent(id)}`);
export const makeKey = () => call<Key>('/keys', undefined, { method: 'POST' });
