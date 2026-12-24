import { doubt } from './agents.fixtures'

// A made-up queue and lab review API, shaped like src/agents/types.ts. All of it is synthetic.
const at = '2026-12-21T15:30:00Z'

const review = {
  id: 'r1',
  results: [
    { test: 'Potassium', shown: '6.9 mmol/L', range: '3.5 to 5', flags: ['Above its range'], earlier: [4.4, 4.1] },
    { test: 'Sodium', shown: '139 mmol/L', range: '135 to 145', flags: [] },
  ],
  draft: 'Your potassium was 6.9 mmol/L, above the range of 3.5 to 5 that came with it.',
  standard: 'A new lab result is in your record. The clinic’s staff have seen it.',
  checks: [
    { check: 'Every number is in the record', ok: true, detail: '6.9, 3.5 and 5 match.' },
    { check: 'No advice about treatment', ok: true, detail: 'None found.' },
  ],
  attempts: 1,
  model: 'scripted',
  cost_usd: 0.00012,
  second_opinion: { ...doubt, rules: true },
}

const item = (fields) => ({
  urgency: 'soon', mrn: 'MRN1001', patient_name: 'Mateo Rivera', created_at: at, state: 'open', resolution: null,
  case_id: null, review: null, ...fields,
})

export const queueItems = () => [
  item({ id: 'q1', kind: 'result', urgency: 'urgent', title: 'Potassium is above its range', reason: 'An unusual result waits for a person.', review }),
  item({ id: 'q2', kind: 'approval', title: 'A code match waits for approval', reason: 'It changes how later results are read.', case_id: 'case-new' }),
  item({ id: 'q3', kind: 'request', urgency: 'routine', title: 'Asked the clinic to look for Hemoglobin', reason: 'A patient asked from the chat.', to: 'clinic' }),
  item({ id: 'q4', kind: 'handover', urgency: 'routine', title: 'A value that is not a number', reason: 'The agent handed it over.', case_id: 'case-old', state: 'closed', resolution: 'Marked as done' }),
]

const scenarios = [
  { id: 'routine', title: 'Ordinary results', patient_name: 'Chidi Okafor' },
  { id: 'falling', title: 'Falling every time', patient_name: 'Sam O’Neil' },
  { id: 'high', title: 'A high potassium', patient_name: 'Mateo Rivera' },
]

/** Answers the queue and review calls. Call it after mockAgents, so that it comes first. `fail` is a status for "METHOD /path" */
export async function mockQueue(page, { items = queueItems(), fail = {}, decisions, found = null } = {}) {
  const state = { items, sent: [] }
  await page.route(/\/api\/agents\/(queue|reviews)/, async (route) => {
    const request = route.request()
    const path = new URL(request.url()).pathname.replace(/^.*\/api\/agents/, '')
    const method = request.method()
    const json = (data, status = 200) => route.fulfill({ status, json: data })
    if (method !== 'GET') state.sent.push({ path, body: request.postDataJSON() })
    if (fail[`${method} ${path}`]) return json({ detail: 'No' }, fail[`${method} ${path}`])

    if (path === '/queue') return json({ items: state.items, open: state.items.filter((i) => i.state === 'open').length, decisions })
    if (path === '/reviews/scenarios') return json({ items: scenarios })
    if (path === '/reviews') {
      const sent = request.postDataJSON().scenario === 'routine'
      if (!sent) state.items = [item({ id: 'q9', kind: 'result', urgency: 'urgent', title: 'A new high potassium', reason: 'Unusual.', review }), ...state.items]
      return json({ sent, mrn: sent ? 'MRN1002' : 'MRN1001', patient_name: sent ? 'Chidi Okafor' : 'Mateo Rivera', queue_id: sent ? null : 'q9', second_opinion: sent ? { ...doubt, needs_person: false, sure: 0.03 } : request.postDataJSON().scenario === 'falling' ? doubt : null })
    }
    if (path.endsWith('/words')) {
      const { text } = request.postDataJSON()
      const ok = !text.includes('worry')
      return json({ text, passed: ok, checks: [{ check: 'It doesn’t reassure or alarm', ok, detail: ok ? 'It does neither' : 'It says “don’t worry”' }, { check: 'It is short', ok: true, detail: 'Yes' }] })
    }
    if (path.endsWith('/look')) return json({ case_id: found })
    const close = path.match(/^\/queue\/([^/]+)\/close$/)
    if (close) {
      const how = request.postDataJSON().how
      state.items = state.items.map((i) => (i.id === close[1] ? { ...i, state: 'closed', resolution: `Closed: ${how}` } : i))
      return json({})
    }
    return json({ detail: 'Not found' }, 404)
  })
  return state
}
