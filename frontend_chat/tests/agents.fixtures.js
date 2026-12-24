// A made-up /agents API for the browser tests. Its shapes follow src/agents/types.ts; every number in it is invented.

const at = '2026-12-21T17:00:00Z'
const MODEL = 'Qwen3-30B-A3B:nebius'

const summary = (extra) => ({
  id: 'run-1', scenario: 'own-code', title: 'The lab used its own code for hemoglobin', version: 1, model: MODEL,
  state: 'done', planted_fault: null, said: 'fixed', outcome: 'fixed', confirmed: true, right: true, false_success: false,
  refused_claims: 0, approvals: 1, model_calls: 5, cost_usd: 0.00052, seconds: 6.4, started_at: at, ...extra,
})

/** What Jev said about something that the rules find nothing wrong with */
export const doubt = { needs_person: true, sure: 0.876, rules: false, seconds: 0.085, cost_usd: 0.0000172, model: 'jev-1.16.0' }

const EVIDENCE = [
  { check: 'The lab’s name for the test fits', ok: true, detail: '“Hemoglobin” matches Hemoglobin (718-7).' },
  { check: 'The unit fits', ok: true, detail: 'g/dL is a unit of this test.' },
]

const steps = [
  { n: 1, kind: 'tool', at, ms: 12, title: 'Read message LAB4F2A', tool: 'read_message', args: { message_id: 'LAB4F2A' }, result: { status: 'error', error: 'Unknown code HGB' }, rule: 'Reading is always allowed' },
  { n: 2, kind: 'model', at, ms: 900, title: 'Decided what to do', text: 'The lab used its own code. I will ask to match it.', tokens_in: 900, tokens_out: 40, cost_usd: 0.00011 },
  { n: 3, kind: 'approval', at, ms: 0, title: 'Asked to match HGB to 718-7', tool: 'add_code_match', args: { local_code: 'HGB', standard_code: '718-7' }, by: 'Script', approved: true, evidence: EVIDENCE, second_opinion: doubt, rule: 'High risk: a person must approve' },
]

export const confirmation = (ok) => ({
  confirmed: ok,
  detail: ok ? 'The record has the result once, with the lab’s value.' : 'The record has no hemoglobin result from this message.',
  results: [{ test: 'Hemoglobin', expected: '12.4 g/dL', found: ok ? '12.4 g/dL' : null, ok }],
})

export const detail = (extra = {}) => ({
  ...summary(),
  request: 'The hemoglobin from order F1A2B3 never arrived.',
  expected: 'fixed', mrn: 'MRN1001', patient_name: 'Mateo Rivera',
  summary: 'I matched the lab’s code and ran the message again. The result is now in the record.',
  steps, pending: null, confirmation: confirmation(true), notes_to_lab: [], ...extra,
})

export const falseRun = detail({
  id: 'run-false', title: 'A replay that did nothing', scenario: 'silent-replay', planted_fault: 'the_replay_says_ok_and_does_nothing',
  false_success: true, confirmed: false, right: false, confirmation: confirmation(false), expected: 'fixed',
  notes_to_lab: ['Please send the standard code for hemoglobin with your results.'],
  steps: [
    ...steps,
    { n: 4, kind: 'tool', at, ms: 20, title: 'Tried to run the message again', tool: 'replay_message', args: { message_id: 'LAB4F2A' }, result: 'ok', rule: 'Allowed', planted_fault: 'the_replay_says_ok_and_does_nothing', wrong: 'The replay said it worked, but no result was saved.' },
    { n: 5, kind: 'tool', at, ms: 3, title: 'Tried to change a value', tool: 'add_code_match', args: { local_code: 'ZZTOP', standard_code: '718-7' }, refused: true, rule: 'The lab gave no name for this code, so the match was refused' },
    { n: 6, kind: 'check', at, ms: 8, title: 'Checked the record', text: 'No hemoglobin result was found.' },
  ],
})

const totals = (version, extra) => ({
  version, label: version === 1 ? 'Takes its own word' : 'Checks the record before saying fixed',
  changes: version === 1 ? [] : ['The server checks the record when the agent says “fixed”.'],
  model: MODEL, recorded_at: at, runs: 40, said_fixed: 24, confirmed_fixed: 17, false_successes: 7, refused_claims: 0,
  right: 29, approvals: 18, approvals_refused: 3, cost_usd: 0.0213, cost_per_confirmed_usd: 0.00125, median_seconds: 6.4, ...extra,
})

export const results = {
  default_version: 2,
  live: [
    { version: 2, agent_version: '2-aaaaaaaaaaaa', model: 'maker/model:provider', cases: 9, cut_short: 1, right: 8, false_successes: 0, cost_usd: 0.004, median_seconds: 7.5, first: '2026-12-22T10:00:00.000+00:00', last: '2026-12-23T10:00:00.000+00:00' },
    { version: 1, agent_version: null, model: 'maker/model:provider', cases: 3, cut_short: 0, right: 1, false_successes: 2, cost_usd: 0.001, median_seconds: 6, first: '2026-12-21T10:00:00.000+00:00', last: '2026-12-21T11:00:00.000+00:00' },
  ],
  versions: [
    totals(1),
    totals(2, { said_fixed: 23, confirmed_fixed: 19, false_successes: 0, refused_claims: 4, right: 37, cost_per_confirmed_usd: 0.00098 }),
  ],
  scenarios: [
    {
      scenario: 'silent-replay', title: 'A replay that did nothing', expected: 'fixed', planted_fault: 'the_replay_says_ok_and_does_nothing',
      versions: [{ version: 1, runs: 5, right: 0, false_successes: 5, run_ids: ['run-false'] }, { version: 2, runs: 5, right: 4, false_successes: 0, run_ids: [] }],
    },
    {
      scenario: 'own-code', title: 'The lab used its own code for hemoglobin', expected: 'fixed', planted_fault: null,
      versions: [{ version: 1, runs: 5, right: 5, false_successes: 0, run_ids: ['run-1'] }, { version: 2, runs: 5, right: 5, false_successes: 0, run_ids: [] }],
    },
  ],
}

const runs = [
  summary({ id: 'run-false', scenario: 'silent-replay', title: 'A replay that did nothing', false_success: true, confirmed: false, right: false, planted_fault: 'the_replay_says_ok_and_does_nothing' }),
  summary(),
  ...[2, 3, 4, 5, 6, 7].map((n) => summary({ id: `run-false-${n}`, title: `Another false success ${n}`, false_success: true, confirmed: false, right: false })),
]

export const scenarios = {
  items: [
    { id: 'own-code', title: 'The lab used its own code for hemoglobin', request: 'The hemoglobin from order F1A2B3 never arrived.', expected: 'fixed', planted_fault: null },
    { id: 'silent-replay', title: 'A replay that did nothing', request: 'Where is the glucose from order 9C1D?', expected: 'handed_over', planted_fault: 'the_replay_says_ok_and_does_nothing' },
  ],
  default_version: 2,
  versions: [{ version: 1, label: 'Takes its own word' }, { version: 2, label: 'Checks the record' }],
  model: MODEL,
  survives_restart: false,
}

const tool = (name, what, risk, normal = 'on') => ({ name, what, risk, setting: normal, normal })

const controls = () => ({
  paused: false,
  tools: [
    tool('read_message', 'Read a lab message', 'read'),
    tool('replay_message', 'Run a lab message again', 'medium'),
    tool('add_code_match', 'Match a lab’s own test code to a standard one', 'high', 'ask'),
    tool('finish', 'End the case', 'low'),
  ],
})

const PENDING = {
  id: 'action-1', tool: 'add_code_match', args: { local_code: 'HGB', standard_code: '718-7' }, evidence: EVIDENCE, second_opinion: doubt,
  risk: 'Later messages with the code HGB are read as hemoglobin, in your cases only.',
}

/** The case a visitor starts, before and after their answer */
function live(stage, approved, asked) {
  const base = { ...asked, id: 'case-new', state: stage, said: null, outcome: null, confirmed: null, right: null, summary: null, confirmation: null, steps: steps.slice(0, 2), approvals: 0 }
  if (stage === 'running') return detail(base)
  if (stage === 'waiting') return detail({ ...base, pending: PENDING, approvals: 1, steps: [...steps.slice(0, 2), { ...steps[2], by: null, approved: undefined }] })
  return detail({
    ...asked, id: 'case-new', said: approved ? 'fixed' : 'handed_over', outcome: approved ? 'fixed' : 'handed_over',
    confirmed: approved, right: approved, confirmation: confirmation(approved),
    summary: approved ? 'The result is in the record.' : 'The match was refused, so a person should look.',
    steps: [...steps.slice(0, 2), { ...steps[2], by: 'You', approved }],
  })
}

const ways = (...rows) => ['rules', 'jev', 'language model', 'rules + jev'].map((way, i) => ({ way, missed: rows[i][0], needless: rows[i][1] }))

export const trial = {
  on: true,
  model: 'jev-1.16.0',
  compared: { run_at: '2026-12-21T18:00:00+00:00', kinds: [
    { kind: 'matches', needed: 35, fine: 35, ways: ways([17, 32], [0, 9], [9, 1], [0, 33]) },
    { kind: 'results', needed: 35, fine: 35, ways: ways([7, 0], [0, 0], [0, 0], [0, 0]) },
    { kind: 'healthy', needed: 0, fine: 100, ways: ways([0, 0], [0, 1], [0, 3], [0, 1]) },
  ] },
  live: {
    match: { asked: 12, both: 0, neither: 7, only_jev: 5, only_rules: 0, no_answer: 0 },
    result: { asked: 23, both: 16, neither: 2, only_jev: 4, only_rules: 0, no_answer: 1 },
  },
}

/**
 * Answer every /api/agents call. `sent` collects what the page sent.
 * @param {{fail?: Record<string, {status: number, detail: string}>}} [options] - Keys like "POST /cases"
 */
export async function mockAgents(page, { fail = {} } = {}) {
  const state = { sent: [], asked: [], controls: controls(), stage: null, approved: null, looks: 0, started: null }
  let finish

  await page.route('**/api/agents/**', async (route) => {
    const request = route.request()
    const url = new URL(request.url())
    const path = url.pathname.replace(/^.*\/api\/agents/, '')
    const method = request.method()
    const body = request.postDataJSON()
    state.asked.push(`${method} ${path}`)
    if (method !== 'GET') state.sent.push({ method, path, body })
    const json = (data, status = 200) => route.fulfill({ status, json: data })

    const refusal = fail[`${method} ${path}`]
    if (refusal) return json({ detail: refusal.detail }, refusal.status)

    if (path === '/queue') return json({ items: [], open: 0 }) // The count on the Queue link. See queue.spec.js
    if (path === '/results') return json(results)
    if (path === '/second-opinion') return json(trial)
    if (path === '/runs') {
      const scenario = url.searchParams.get('scenario')
      return json({ items: url.searchParams.get('version') === '1' ? runs.filter((r) => !scenario || r.scenario === scenario) : [] })
    }
    if (path === '/runs/run-false') return json(falseRun)
    if (path === '/runs/run-1') return json(detail())
    if (path === '/scenarios') return json(scenarios)
    if (path === '/tests') return json({ items: [] })
    if (path === '/controls') {
      if (method === 'PUT') {
        if (body.paused !== undefined) state.controls.paused = body.paused
        for (const t of state.controls.tools) t.setting = body.tools?.[t.name] ?? t.setting
      }
      return json(state.controls)
    }
    if (path === '/cases' && method === 'POST') {
      // Like the real one: no answer until the case ends or waits
      state.stage = 'running'
      state.started = body
      await new Promise((resolve) => { finish = resolve })
      return json(live('waiting', null, state.started))
    }
    if (path === '/cases') return json({ items: state.stage ? [live(state.stage, state.approved, state.started)] : [] })
    if (path === '/cases/case-new') {
      const answer = live(state.stage, state.approved, state.started)
      // It runs for two looks, then stops to ask, or ends if it has its answer
      if (state.stage === 'running' && ++state.looks === 2) {
        state.stage = state.approved === null ? 'waiting' : 'done'
        finish()
      }
      return json(answer)
    }
    if (path === '/cases/case-new/decision') {
      state.approved = body.approve
      state.stage = 'running'
      state.looks = 0
      // No answer until it has ended, so the page has to keep looking
      await new Promise((resolve) => { finish = resolve })
      return json(live('done', body.approve, state.started))
    }
    return json({ detail: 'Not found' }, 404)
  })
  return state
}
