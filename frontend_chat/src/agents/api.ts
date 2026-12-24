// The calls to /agents. Every one goes through request(), which adds the session.
import { featureUrl, request } from '../services/api';
import type {
  CaseDetail, CaseSummary, CheckedWords, CloseHow, Controls, ControlsChange, Habits, QueueItem, Results, ReviewOutcome, ReviewScenario, Scenarios, AuditResource,
  SecondOpinionTrial, Experiment, ExperimentConversation, ExperimentRun, ExperimentSession, ExperimentStatus,
  RecordedTest, SavedTest,
} from './types';

const url = (path: string, params?: Record<string, string | number>): string => featureUrl(`/agents${path}`, params);
const get = async <T>(path: string, params?: Record<string, string | number>) => (await request(url(path, params))) as T;
const list = async <T>(path: string, params?: Record<string, string | number>) => (await get<{ items: T[] }>(path, params)).items;
const send = async <T>(method: 'POST' | 'PUT', path: string, json: unknown) => (await request(url(path), { method, json })) as T;

const part = encodeURIComponent;

export const fetchResults = () => get<Results>('/results');
export const fetchTrial = () => get<SecondOpinionTrial>('/second-opinion');
export const fetchRuns = (filter: { version: number; scenario?: string }) => list<CaseSummary>('/runs', filter);
export const fetchRun = (id: string) => get<CaseDetail>(`/runs/${part(id)}`);
export const fetchScenarios = () => get<Scenarios>('/scenarios');
export const fetchCases = () => list<CaseSummary>('/cases');
export const fetchCase = (id: string) => get<CaseDetail>(`/cases/${part(id)}`);

/** Answers only when the case has ended or waits for a person */
export const startCase = (scenario: string, version: number) => send<CaseSummary | null>('POST', '/cases', { scenario, version });
export const decide = (caseId: string, actionId: string, approve: boolean) =>
  send<unknown>('POST', `/cases/${part(caseId)}/decision`, { action_id: actionId, approve });

export const fetchTests = () => list<SavedTest>('/tests');
export const fetchTest = (id: string) => get<SavedTest>(`/tests/${part(id)}`);
export const saveTest = (caseId: string) => send<SavedTest>('POST', '/tests', { case: caseId });
/** Answers when every version has ended */
export const runTest = (id: string) => send<SavedTest>('POST', `/tests/${part(id)}/run`, {});
export const undoMatch = (caseId: string, localCode: string) => send<CaseDetail>('POST', `/cases/${part(caseId)}/undo-match`, { local_code: localCode });

export const fetchAuditTrail = (caseId: string) => get<{ entry: { resource: AuditResource }[] }>(`/cases/${part(caseId)}/audit`);

export const fetchControls = () => get<Controls>('/controls');
export const saveControls = (change: ControlsChange) => send<Controls>('PUT', '/controls', change);

export const fetchQueue = () => get<{ items: QueueItem[]; open: number; decisions?: Habits }>('/queue');
export const closeItem = (id: string, how: CloseHow) => send<unknown>('POST', `/queue/${part(id)}/close`, { how });
export const checkWords = (id: string, text: string) => send<CheckedWords>('POST', `/queue/${part(id)}/words`, { text });
/** Answers only when the agent's case has ended or waits. case_id is null if no message of the lab fits */
export const lookForResult = (id: string) => send<{ case_id: string | null }>('POST', `/queue/${part(id)}/look`, {});
export const fetchReviewScenarios = () => list<ReviewScenario>('/reviews/scenarios');
export const runReview = (scenario: string) => send<ReviewOutcome>('POST', '/reviews', { scenario });

// Experiments have their own path, beside /agents
const experiments = async <T>(path: string) => (await request(featureUrl(`/experiments${path}`))) as T;
export const fetchExperiments = () => experiments<ExperimentStatus & { items: Experiment[] }>('');
export const fetchExperiment = (id: string) =>
  experiments<ExperimentStatus & { experiment: Experiment; runs: ExperimentRun[] }>(`/${part(id)}`);
export const fetchExperimentRun = (id: string) => experiments<{ run: ExperimentRun; sessions: ExperimentSession[] }>(`/runs/${part(id)}`);
export const fetchExperimentSession = (run: string, n: number) =>
  experiments<ExperimentConversation>(`/runs/${part(run)}/sessions/${n}`);
export const fetchRecorded = () => experiments<{ items: RecordedTest[] }>('/recorded');
