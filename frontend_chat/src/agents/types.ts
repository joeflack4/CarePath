// What /agents answers. The server side is features/agents. See docs/design-agents.md.

export type Setting = 'on' | 'ask' | 'off';
export type Outcome = 'fixed' | 'already_there' | 'handed_over';
export type CaseState = 'running' | 'waiting' | 'done' | 'stopped'; // stopped: by a limit, a pause or an error

export interface ToolCall {
  name: string;
  args: Record<string, string>;
}

/** What the server checked about a proposed code match, for the person who decides */
export interface Evidence {
  check: string; // "The lab's name for the test fits"
  ok: boolean;
  detail: string;
}

export interface Step {
  n: number;
  kind: 'model' | 'tool' | 'approval' | 'check';
  at: string; // ISO time
  ms: number;
  title: string; // One line, such as "Read message LAB4F2A"
  text?: string | null; // What the model wrote, or what the check found
  tool?: string;
  args?: Record<string, string>;
  result?: unknown; // What the tool answered, as the agent saw it
  rule?: string; // Why the server allowed, stopped or repeated it
  refused?: boolean; // The server didn't let it happen
  planted_fault?: string | null; // Set where we made a tool misbehave on purpose
  wrong?: string | null; // Set on the step where the case went wrong, with the reason
  by?: string | null; // Who decided an approval: "You" or "Script"
  approved?: boolean;
  evidence?: Evidence[];
  tokens_in?: number;
  tokens_out?: number;
  cost_usd?: number;
}

export interface PendingAction {
  id: string;
  tool: string;
  args: Record<string, string>;
  evidence: Evidence[];
  risk: string; // One sentence on what approving changes
}

export interface Confirmation {
  confirmed: boolean; // The record has every result of the lab's message, once, with the right value
  detail: string;
  results: { test: string; expected: string; found: string | null; ok: boolean }[];
}

/** GET /agents/runs and GET /agents/cases answer {items: CaseSummary[]} */
export interface CaseSummary {
  id: string;
  scenario: string;
  title: string;
  version: number;
  model: string; // "scripted" when no real model was used
  state: CaseState;
  planted_fault: string | null;
  said: Outcome | null; // The agent's first claim, even if the server refused it
  outcome: Outcome | null; // How the case ended
  confirmed: boolean | null; // What the record says. null until the case ends
  right: boolean | null; // The ending we wanted for this test case
  false_success: boolean; // Said fixed, and the record doesn't have it
  refused_claims: number; // Times the server refused "fixed" because the record didn't agree
  approvals: number;
  model_calls: number;
  cost_usd: number;
  seconds: number; // Working time, without waiting for a person
  started_at: string;
}

export interface CaseDetail extends CaseSummary {
  request: string; // What the clinic wrote
  expected: Outcome;
  mrn: string | null; // To open the patient's page
  patient_name: string | null;
  summary: string | null; // The agent's closing words
  steps: Step[];
  pending: PendingAction | null;
  confirmation: Confirmation | null;
  notes_to_lab: string[]; // Drafts. Never sent
}

export interface VersionTotals {
  version: number;
  label: string;
  changes: string[]; // What's different from the version before
  model: string;
  recorded_at: string;
  runs: number;
  said_fixed: number; // Its first claim was fixed or already_there, even if the server refused it
  confirmed_fixed: number; // Said fixed, and the record confirms
  false_successes: number;
  refused_claims: number;
  right: number;
  approvals: number;
  approvals_refused: number; // Asked for something a person should refuse
  cost_usd: number;
  cost_per_confirmed_usd: number | null;
  median_seconds: number;
}

export interface ScenarioResult {
  scenario: string;
  title: string;
  expected: Outcome;
  planted_fault: string | null;
  versions: { version: number; runs: number; right: number; false_successes: number; run_ids: string[] }[];
}

export interface Results {
  versions: VersionTotals[]; // Oldest first
  scenarios: ScenarioResult[];
}

export interface ScenarioChoice {
  id: string;
  title: string;
  request: string;
  expected: Outcome;
  planted_fault: string | null;
}

export interface Scenarios {
  items: ScenarioChoice[];
  versions: { version: number; label: string }[];
  model: string; // "scripted" when this deployment has no real model
  survives_restart: boolean; // Are visitors' cases kept in a database?
}

export interface ToolControl {
  name: string;
  what: string; // "Match a lab's own test code to a standard one"
  risk: 'read' | 'low' | 'medium' | 'high';
  setting: Setting;
  normal: Setting;
}

export interface Controls {
  paused: boolean;
  tools: ToolControl[];
}

/** PUT /agents/controls. Leave out what doesn't change */
export interface ControlsChange {
  paused?: boolean;
  tools?: Record<string, Setting>;
}
