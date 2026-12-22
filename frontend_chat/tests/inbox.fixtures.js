// A made-up /inbox API, shaped like src/agents/types.ts. All of it is synthetic.
export const messages = () => [
  {
    id: 'm3', title: 'About your potassium result', at: '2026-12-21T15:30:00Z', read: false, written_by: 'model',
    text: 'Your potassium was 6.9 mmol/L, above the range of 3.5 to 5 that came with it.\n\nThe clinic’s staff have seen it.',
  },
  { id: 'm2', title: 'A new result is in', text: 'A new lab result is in your record.', at: '2026-12-20T09:00:00Z', read: false, written_by: 'standard' },
  { id: 'm1', title: 'An earlier result is in', text: 'A new lab result is in your record.', at: '2026-12-01T09:00:00Z', read: true, written_by: 'standard' },
]

/** Answers every /inbox call. `route` is the answer about a question, `fail` a status for "METHOD /path" */
export async function mockInbox(page, { items = messages(), route = { to: 'chat', reason: '', offer: null, notice: null, test: null }, fail = {} } = {}) {
  const state = { items, sent: [], asked: [] }
  await page.route('**/api/inbox**', async (intercepted) => {
    const request = intercepted.request()
    const url = new URL(request.url())
    const path = url.pathname.replace(/^.*\/api\/inbox/, '')
    const method = request.method()
    const json = (data, status = 200) => intercepted.fulfill({ status, json: data })
    state.asked.push(`${method} ${path}${url.search}`)
    if (method !== 'GET') state.sent.push({ method, path, body: request.postDataJSON() })
    if (fail[`${method} ${path}`]) return json({ detail: 'No' }, fail[`${method} ${path}`])

    if (path === '' && method === 'GET') return json({ items: state.items, unread: state.items.filter((m) => !m.read).length })
    if (path === '/route') return json(route)
    if (path === '/requests') return json({}, 201)
    const read = path.match(/^\/([^/]+)\/read$/)
    if (read && method === 'POST') {
      state.items = state.items.map((m) => (m.id === read[1] ? { ...m, read: true } : m))
      return intercepted.fulfill({ status: 204 })
    }
    return json({ detail: 'Not found' }, 404)
  })
  return state
}
