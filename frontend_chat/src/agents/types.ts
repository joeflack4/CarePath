// What /agents answers. The server side is features/agents. See docs/design-agents.md.

export type Setting = 'on' | 'ask' | 'off';
export type Outcome = 'fixed' | 'already_there' | 'handed_over';
export type CaseState = 'running' | 'waiting' | 'done' | 'stopped'; // stopped: by a limit, a pause or an error

export interface ToolCall {
  name: string;
  args: Record<string, string>;
}

/** What Jev, a small decision model, thinks beside the fixed rules. It can ask for a person about a new lab result. For a code match it changes nothing */
export interface SecondOpinion {
  needs_person: boolean;
  sure: number; // 0 to 1: how likely it finds that a person is needed
  rules: boolean; // Do the fixed rules want a person?
  seconds: number;
  cost_usd: number;
  model: string;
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
  second_opinion?: SecondOpinion;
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
  asking_jev?: boolean; // Its second opinion may come in a moment
  second_opinion?: SecondOpinion; // Only for a code match, and only if Jev answered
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
  engine?: string | null; // "temporal" when a Temporal workflow runs the case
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
  code_matches?: CodeMatch[]; // Only for your own case, once it has ended
}

/** An AuditEvent or a Provenance, as far as the page reads it */
export interface AuditResource {
  resourceType: 'AuditEvent' | 'Provenance';
  id: string;
  recorded: string;
  agent: { who: { display: string } }[];
  outcome?: string; // AuditEvent: "0" is success
  subtype?: { code: string; display: string }[];
  target?: { reference: string }[]; // Provenance
}

/** What one of the lab's own codes was taken for, and what came of it */
export interface CodeMatch {
  local_code: string;
  standard_code: string;
  test: string;
  message_id: string;
  reason: string;
  approved_by: string | null; // null: nobody was asked, because the tool was set to on
  at: string;
  evidence: Evidence[];
  undone: { by: string; at: string; finished: boolean } | null; // Not finished: the app stopped in the middle, so undo it again
  results: { id: string; test: string; value: string; taken_at: string; message_id: string; goes_back_to: string | null }[];
}

/** How a case ended, without its steps */
export interface Ending extends Pick<CaseSummary, 'version' | 'model' | 'state' | 'said' | 'outcome' | 'confirmed' | 'right' | 'false_success' | 'refused_claims'
  | 'approvals' | 'model_calls' | 'cost_usd' | 'seconds' | 'started_at'> {
  agent_version: string | null;
  summary: string | null;
  expected: Outcome;
  model_failed: boolean; // Trouble with the provider, which says nothing about the agent
  check: string | null; // What the record showed
  wrong: string | null; // What went wrong
}

/** GET /agents/tests/{id}: a test case made from a case that went wrong */
export interface SavedTest {
  id: string;
  case_id: string;
  scenario: string;
  title: string;
  request: string;
  planted_fault: string | null;
  expected: Outcome;
  before: Ending; // The case it was made from
  runs: Ending[]; // The last run, one for each version. Empty until it has run
  created_at: string;
  ran_at: string | null;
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

/** Totals of all visitors' own cases, for one exact version of the agent and one model */
export interface LiveTotals {
  version: number;
  agent_version: string | null; // With a hash of its prompt and tools. Null for cases from before it was kept
  model: string;
  cases: number;
  cut_short: number; // By trouble with the model's provider or a restart. Not in the other numbers
  right: number;
  false_successes: number;
  cost_usd: number;
  median_seconds: number | null;
  first: string;
  last: string;
}

export interface Results {
  live: LiveTotals[]; // Newest first
  default_version: number;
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
  default_version: number; // What a new case gets unless the visitor chooses
  model: string; // "scripted" when this deployment has no real model. Not always a model's name: the agent service may have its own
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

/** What the server says about one new lab result, by fixed rules */
export interface ReviewedResult {
  test: string;
  shown: string; // "6.9 mmol/L"
  range: string | null; // "3.5 to 5"
  flags: string[]; // "Above its range". Empty for a routine one
  earlier?: number[]; // The values before, newest first
}

/** A new set of results that the lab review agent looked at. Only unusual ones reach a person */
export interface Review {
  id: string;
  results: ReviewedResult[]; // Unusual ones first
  draft: string | null; // What the model wrote for the patient. null if nothing it wrote passed the checks
  standard: string; // The fixed wording a person can send instead
  checks: Evidence[]; // What the server checked in the draft
  attempts: number; // How often the model tried
  second_opinion?: SecondOpinion | null;
  model: string;
  cost_usd: number;
}

export type QueueKind = 'approval' | 'handover' | 'result' | 'request' | 'check';
export type Urgency = 'urgent' | 'soon' | 'routine';

/** Something that waits for the admin. GET /agents/queue answers {items: QueueItem[], open: number, decisions: Habits}, most urgent first */
export interface QueueItem {
  id: string;
  kind: QueueKind; // approval, handover: a case. result: a review. request: a patient asked for something. check: a code match looks wrong
  urgency: Urgency;
  title: string;
  reason: string; // Why a person is needed
  mrn: string | null;
  patient_name: string | null;
  created_at: string;
  state: 'open' | 'closed';
  resolution: string | null; // How it was closed, in words
  case_id: string | null; // For approval, handover and check: #agents/case/<id>
  match?: CodeMatch | null; // For an open check: the match as it is now, with its results
  review: Review | null; // For result
  to?: 'clinic' | 'person' | null; // For request. clinic: a result is missing, so the agent can look for it
}

/** How this visitor decided so far, in the answer of GET /agents/queue. The last 100 decisions about approvals and results */
export interface Habits {
  count: number;
  refused: number; // Approvals refused, and results where the model's words weren't sent
  too_quick: number; // A yes in less than quick_seconds
  quick_seconds: number;
  median_seconds: number | null;
}

/** POST /agents/queue/{id}/close. An approval is closed by deciding in its case. 409 if it's closed already */
export type CloseHow = 'done' | 'send_draft' | 'send_own' | 'send_standard' | 'dont_send'; // done: handover and request. The others: result

/** POST /agents/queue/{id}/words {text}: may a person send these words? What passed can be sent with send_own */
export interface CheckedWords {
  text: string;
  passed: boolean;
  checks: Evidence[];
}

/** GET /agents/reviews/scenarios answers {items: ReviewScenario[]}. POST /agents/reviews {scenario} runs one */
export interface ReviewScenario {
  id: string;
  title: string;
  patient_name: string;
}

export interface ReviewOutcome {
  sent: boolean; // true: routine, so fixed wording went to the patient's inbox at once. false: it's in the queue
  mrn: string;
  patient_name: string;
  queue_id: string | null;
  second_opinion: SecondOpinion | null;
}

/** GET /inbox answers {items: InboxMessage[], unread: number}, newest first. The admin adds ?patient=<mrn> */
export interface InboxMessage {
  id: string;
  title: string;
  text: string;
  at: string;
  read: boolean; // POST /inbox/{id}/read (204), by the patient only
  written_by: 'standard' | 'model' | 'person'; // Fixed wording, or a model's words that a person approved
}

/** POST /inbox/route {text} answers this. It starts nothing, and the text isn't kept */
export interface Route {
  to: 'chat' | 'clinic' | 'person' | 'emergency'; // clinic: a missing result
  reason: string;
  offer: string | null; // The words for a button, if the page should offer to pass it on
  notice: string | null; // Words to show at once and clearly, for what may be an emergency
  test: string | null; // The lab test it names, if it's one we know
}

/** POST /inbox/requests {to: 'clinic' | 'person', test: string | null}. Puts it in the admin's queue (201) */

/** GET /agents/second-opinion: how Jev did on the test sets, and how often it agreed with the rules in the app */
export interface SecondOpinionTrial {
  on: boolean; // Does this copy of the app ask Jev?
  model: string;
  compared: {
    run_at: string;
    kinds: {
      kind: 'matches' | 'results' | 'app' | 'healthy' | 'feed';
      needed: number; // Items where a person was needed
      fine: number;
      ways: { way: 'rules' | 'jev' | 'language model' | 'rules + jev'; missed: number; needless: number }[];
    }[];
  } | null;
  live: Record<'match' | 'result', {
    asked: number; both: number; neither: number; only_jev: number; only_rules: number; no_answer: number;
  }>;
}

// What /experiments answers. The server side is features/experiments. See docs/design-experiments.md.

export interface ExperimentStatus {
  can_run: boolean; // Whether the owner could start one here, not whether this visitor may
  why_not: string | null;
  real_model: boolean; // false: answers come from a script (mock mode)
  model: string | null;
  survives_restart: boolean; // false: results are only in memory
  limits: {
    daily_usd: number; spent_today_usd: number; left_today_usd: number;
    runs_left_today: number; resets_at: string; sessions_per_run: number;
  };
}

export interface MeasureInfo {
  id: string;
  title: string;
  success: string;
  judged_by: 'code' | 'model';
  targets?: Targets | null; // Only on an experiment's measures, not on a run's
}

export interface Targets {
  acceptable: number;
  target: number | null;
  better: 'higher' | 'lower';
  proposed: boolean; // Not approved yet
  min_samples: number; // With fewer, a miss isn't called poor
  critical: boolean;
}

export interface Measure extends MeasureInfo {
  successes: number;
  failures: number;
  not_judged: number;
  rate: number | null; // null: nothing to count
  low: number | null;
  high: number | null;
}

export interface ExperimentPart {
  id: string;
  title: string;
  about: string;
  purpose: 'measure' | 'improve'; // improve: used while changing the chat, so its numbers look better than they are
  sessions: number;
  expected_usd: number;
  latest: ExperimentRun | null; // The newest run that counts
}

export interface Experiment {
  id: string;
  title: string;
  question: string;
  subject: string;
  about: string;
  limits: string; // What its numbers can't show
  questions_version: number;
  judge_version: number;
  measures: MeasureInfo[];
  parts: ExperimentPart[];
  runs: number;
  last_run: ExperimentRun | null; // The newest one, whether or not it counts
}

export interface ExperimentRun {
  id: string;
  experiment: string;
  part: string;
  part_title: string;
  purpose: 'measure' | 'improve';
  state: 'running' | 'incomplete' | 'finished';
  counted: boolean;
  why_not_counted: string | null;
  can_continue: boolean;
  why_not_continue: string | null;
  series: string; // Compare only runs with the same one
  started_by: { kind: 'workflow'; event: string; url: string } | { kind: 'local' };
  started_at: string;
  updated_at: string;
  finished_at: string | null;
  live: boolean; // Ran on Cloud Run
  real_model: boolean;
  versions: {
    app: string; prompt: string | number | null; prompt_fingerprint: string;
    model: string; model_settings: Record<string, string | number>;
    questions: number; questions_fingerprint: string; judge: number;
  };
  sessions_planned: number;
  sessions_done: number;
  sessions_failed: number;
  measures: Measure[];
  providers: Record<string, number>;
  cost_usd: number;
  cost_estimated: boolean;
  median_seconds: number | null;
  working_seconds: number;
}

export interface ExperimentSession {
  id: string;
  run: string;
  n: number;
  state: 'asking' | 'waiting' | 'done' | 'failed'; // waiting: it failed, and will be tried again
  question_id: string;
  patient: string;
  question: string;
  results: Record<string, { success: boolean | null; why: string }>; // By measure. Empty until judged
  refused: boolean | null;
  provider: string | null;
  seconds: number | null;
  cost_usd: number;
  cost_estimated: boolean;
  tries: number;
  claimed_at: string;
  started_at: string;
  finished_at: string | null;
}

export type ExperimentTurn =
  | { role: 'user'; text: string; at: string }
  | { role: 'assistant'; text: string; at: string; seconds: number; provider: string | null; refused: boolean | null; reason: string | null };

/** One session with everything */
export interface ExperimentConversation extends ExperimentSession {
  expected?: string;
  turns?: ExperimentTurn[];
  errors?: { at: string; error: string }[];
  record?: string | null; // The rules and the patient's record as the model saw them
}

// The tests that were run before experiments or beside them, from their files. See features/experiments/recorded.py

export type RecordedMeasure = { id: string; title: string; targets: Targets | null } & (
  | { recorded: false }
  | {
    recorded: true; better: 'higher' | 'lower'; successes: number; failures: number;
    questions: number; // Different ones. The range is worked out for these
    rate: number | null; low: number | null; high: number | null;
  }
);

export interface RecordedRow {
  label: string;
  model: string | null;
  answers: number;
  questions: number;
  failed: number;
  cost_usd: number | null;
  median_seconds: number | null;
  measures: RecordedMeasure[];
}

export interface RecordedTest {
  id: string;
  title: string;
  subject: string;
  question: string;
  judged: string;
  unit: string; // What was asked, such as "cases"
  run_at: string;
  groups: { title: string; run_at: string; file: string; note: string; rows: RecordedRow[] }[];
}
