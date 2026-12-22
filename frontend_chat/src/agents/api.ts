// The calls to /agents. Every one goes through request(), which adds the session.
import { featureUrl, request } from '../services/api';
import type {
  CaseDetail, CaseSummary, Controls, ControlsChange, Results, Scenarios,
} from './types';

// types.ts doesn't say how a list is wrapped, so take a plain list or {items}, as the rest of the app answers
type List<T> = T[] | { items: T[] };

const url = (path: string, params?: Record<string, string | number>): string => featureUrl(`/agents${path}`, params);
const get = async <T>(path: string, params?: Record<string, string | number>) => (await request(url(path, params))) as T;
const list = async <T>(path: string, params?: Record<string, string | number>) => {
  const answer = await get<List<T>>(path, params);
  return Array.isArray(answer) ? answer : answer.items;
};
const send = async <T>(method: 'POST' | 'PUT', path: string, json: unknown) => (await request(url(path), { method, json })) as T;

const part = encodeURIComponent;

export const fetchResults = () => get<Results>('/results');
export const fetchRuns = (filter: { version: number; scenario?: string }) => list<CaseSummary>('/runs', filter);
export const fetchRun = (id: string) => get<CaseDetail>(`/runs/${part(id)}`);
export const fetchScenarios = () => get<Scenarios>('/scenarios');
export const fetchCases = () => list<CaseSummary>('/cases');
export const fetchCase = (id: string) => get<CaseDetail>(`/cases/${part(id)}`);

/** Answers only when the case has ended or waits for a person */
export const startCase = (scenario: string, version: number) => send<CaseSummary | null>('POST', '/cases', { scenario, version });
export const decide = (caseId: string, actionId: string, approve: boolean) =>
  send<unknown>('POST', `/cases/${part(caseId)}/decision`, { action_id: actionId, approve });

export const fetchControls = () => get<Controls>('/controls');
export const saveControls = (change: ControlsChange) => send<Controls>('PUT', '/controls', change);
