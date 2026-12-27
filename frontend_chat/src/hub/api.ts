// The calls to /data-hub. The app passes them on to the hub.
import { featureUrl, request } from '../services/api';
import type { Full, Kind, Sent } from './types';

export type What = 'good' | 'mistakes' | 'repeat';

export const hubUrl = (path: string, params?: Record<string, string | number | undefined>): string =>
  featureUrl(`/data-hub${path}`, params);

const post = async <T>(path: string, json: unknown) => (await request(hubUrl(path), { method: 'POST', json })) as T;
const part = encodeURIComponent;

export const sendSample = (kind: Kind, what: What) => post<Sent>('/samples', { kind, what });
export const sendFile = (name: string, text: string) => post<Sent>('/files', { name, text });
export const fetchSample = async (kind: Kind, what: What) =>
  (await request(hubUrl(`/samples/${kind}/${what}`))) as { name: string; text: string };
export const fetchRecord = async (id: string) => (await request(hubUrl(`/records/${part(id)}`))) as Full;
export const replay = (id: string, raw: string) => post<{ id: string }>(`/records/${part(id)}/replay`, { raw });
export const dismiss = (id: string) => post<unknown>(`/records/${part(id)}/dismiss`, {});
