// A made-up /data-hub API for the browser tests. Its shapes follow docs/design-data-hub.md; every record in it is invented.

const at = '2026-12-27T17:00:00Z'
const BAD_ID = '00000000-0000-4000-8000-000000000001'
const NEW_ID = '00000000-0000-4000-8000-000000000002'

const BAD = [
  'MSH|^~\\&|LABSYS|DEMOLAB|HUB|DEMO|20260105103000||ORU^R01|LAB002|P|2.5.1',
  'PID|1||MRN1003^^^DEMO^MR||Nguyen^Linh||20160102|F',
  'OBX|1|NM|XX-1^Hemoglobin^LN||13.1|g/dL|11.5-15.5||||F',
].join('\r')

const record = (extra) => ({
  id: BAD_ID, kind: 'hl7', status: 'rejected', summary: 'Lab result LAB002 for MRN1003', file_name: 'lab-mistakes.hl7', line: 2,
  reasons: [{ where: 'OBX 1', text: 'XX-1 is not a lab test that this feed knows.' }], warnings: [], rejected_by: 'validate',
  attempt: 1, replay_of: null, replaced_by: null, run_id: 'run-1', topic: 'intake.hl7', partition: 0, offset: 1,
  received_at: at, updated_at: at, raw: BAD, parsed: null, resources: [],
  events: [{ at, what: 'received', who: 'admin', detail: {} }, { at, what: 'rejected', who: 'airflow', detail: {} }],
  ...extra,
})

/**
 * @param options.available - Whether there is a hub
 * @param options.ready - What is up, of database, kafka and airflow
 * @param options.conflict - Replaying answers 409, as if somebody else got there first
 * @returns what the page sent, and a way to see the records
 */
export async function mockHub(page, { available = true, ready = {}, conflict = false, empty = false } = {}) {
  const records = new Map(empty ? [] : [[BAD_ID, record()]])
  const sent = []
  let looks = 0 // At the new try, which moves on each time

  const counts = () => {
    const all = { hl7: {}, eligibility: {}, claim: {} }
    for (const r of records.values()) all[r.kind][r.status] = (all[r.kind][r.status] ?? 0) + 1
    return all
  }
  const attempts = () => [...records.values()].filter((r) => r.kind === 'hl7').map(({ id, attempt, status, received_at }) => ({ id, attempt, status, received_at }))

  await page.route('**/api/data-hub/**', async (route) => {
    const request = route.request()
    const url = new URL(request.url())
    const path = url.pathname.replace(/^\/api\/data-hub/, '')
    const body = request.method() === 'POST' ? request.postDataJSON() : null
    if (body) sent.push({ path, body })
    const answer = (json, status = 200) => route.fulfill({ status, json })

    if (path === '/status') return answer({ available })
    if (path === '/overview') {
      return answer({
        ready: { database: true, kafka: true, airflow: true, ...ready },
        counts: counts(),
        topics: [
          { name: 'intake.hl7', kind: 'hl7', messages: records.size, waiting: 0 },
          { name: 'intake.eligibility', kind: 'eligibility', messages: 0, waiting: 0 },
          { name: 'intake.claims', kind: 'claim', messages: 0, waiting: 0 },
        ],
        runs: [{ id: 'run-1', dag: 'hl7_results', kind: 'hl7', status: 'success', started_at: at, finished_at: at, counts: { loaded: 1, rejected: 1 }, step: 'load' }],
        checks: { at, passed: 8, failed: 0, warned: 1, tests: [
          { name: 'claim_has_patient', words: 'Every claim has a known patient.', status: 'pass', failures: 0, found: 1 },
          { name: 'covered', words: 'The patient has active coverage on the day of service.', status: 'warn', failures: 1 },
        ] },
      })
    }
    if (path === '/records') {
      const found = [...records.values()].reverse().filter((r) =>
        (!url.searchParams.get('status') || r.status === url.searchParams.get('status')) &&
        (!url.searchParams.get('kind') || r.kind === url.searchParams.get('kind')))
      return answer({ records: found, more: false })
    }
    if (path === '/samples' || path === '/files') {
      const kind = body.kind ?? (body.text.startsWith('MSH') ? 'hl7' : 'eligibility')
      const id = crypto.randomUUID()
      records.set(id, record({ id, kind, status: 'loaded', summary: `A ${kind} record`, reasons: [], rejected_by: null }))
      return answer({ file_id: 'file-1', kind, records: [id] }, 202)
    }
    if (path.startsWith('/samples/')) return answer({ name: 'lab-good.hl7', text: BAD })
    if (path.startsWith('/topics/')) {
      return answer({ messages: [{ partition: 0, offset: 1, at, key: 'abc:MRN1003', record_id: BAD_ID, raw: BAD }] })
    }
    const [, , id, action] = path.split('/')
    const found = records.get(id)
    if (!found) return answer({ detail: 'There is no such record.' }, 404)
    if (action === 'replay') {
      if (conflict) {
        records.set(id, { ...found, status: 'dismissed' })
        return answer({ detail: 'This record isn’t waiting to be fixed any more.' }, 409)
      }
      records.set(id, { ...found, status: 'replayed', replaced_by: NEW_ID })
      records.set(NEW_ID, record({ id: NEW_ID, raw: body.raw, status: 'queued', attempt: 2, replay_of: id, reasons: [], rejected_by: null, events: [] }))
      return answer({ id: NEW_ID }, 202)
    }
    if (action === 'dismiss') {
      records.set(id, { ...found, status: 'dismissed' })
      return answer({ ok: true })
    }
    if (found.id === NEW_ID && ++looks > 1) {
      records.set(id, { ...found, status: 'loaded', resources: [{ resourceType: 'Observation', id: 'lab-1', valueQuantity: { value: 13.1 } }] })
    }
    return answer({ ...records.get(id), attempts: attempts() })
  })
  return { sent, records, BAD_ID, BAD }
}
