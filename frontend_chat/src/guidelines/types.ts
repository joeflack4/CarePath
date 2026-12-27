// The shapes of the contract in docs/design-guidelines.md.

export type Collection = 'guideline' | 'coverage';
export type Source = 'USPSTF' | 'CDC' | 'CMS';

export interface Document {
  id: string;
  collection: Collection;
  source: Source;
  number: string | null;
  title: string;
  url: string;
  published: string | null;
  version: string;
  retrieved: string;
  passages: number;
}

export interface FullDocument extends Document {
  sections: { heading: string; text: string }[];
}

export interface Passage {
  n: number;
  id: string;
  document_id: string;
  collection: Collection;
  source: Source;
  number: string | null;
  title: string;
  section: string;
  text: string;
  url: string;
  published: string | null;
  version: string;
  retrieved: string;
  score: number;
}

export interface Step {
  node: 'decide' | 'look_up' | 'write' | 'check';
  seconds: number;
  summary: string;
  detail: {
    tool?: string;
    arguments?: Record<string, unknown>;
    found?: { id: string; title: string; section: string; score: number }[];
    passed?: boolean;
    problems?: string[];
  } | null;
}

export interface Answer {
  id: string;
  question: string;
  answered: boolean;
  sentences: { text: string; passages: number[] }[];
  passages: Passage[];
  reason: string | null;
  trace: Step[];
  model: string;
  calls: number;
  cost_usd: number;
  seconds: number;
  notice: string;
}

export interface Key {
  key: string;
  expires_at: string;
  url: string;
}
