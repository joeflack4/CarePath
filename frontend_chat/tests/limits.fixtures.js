// A made-up /limits API. CI and staging run with the chat's limit off, and tests/test_limits.py covers the real one.
export const stopped = () => [
  {
    id: 'paused-1', visitor: '9f31c2', account: { role: 'patient', mrn: 'MRN1002', name: 'Chidi Okafor' },
    reason: 'Asked more than 20 questions in an hour, 5 times in a row', since: '2026-12-22T14:00:00Z',
    state: 'paused', offense: 5, blocked_until: null, blocked_for: null,
  },
  {
    id: 'blocked-1', visitor: '4be07a', account: { role: 'patient', mrn: 'MRN1001', name: 'Mateo Rivera' },
    reason: 'Asked more than 20 questions in an hour', since: '2026-12-22T15:00:00Z',
    state: 'blocked', offense: 1, blocked_until: '2026-12-22T16:00:00Z', blocked_for: 3600,
  },
  {
    id: 'blocked-2', visitor: '4be07a', account: { role: 'admin', mrn: null, name: null },
    reason: 'Asked more than 20 questions in an hour, 2 times in a row', since: '2026-12-22T14:30:00Z',
    state: 'blocked', offense: 2, blocked_until: '2026-12-22T16:30:00Z', blocked_for: 5400,
  },
]

/** `api.items` is what the list says, `api.asked` how often it was asked, `api.unblocked` which ids were sent.
 *  Set `api.unblockStatus` to have unblocking fail. */
export async function mockLimits(page, { items = stopped() } = {}) {
  const api = { items, asked: 0, unblocked: [], unblockStatus: 204 }
  await page.route('**/limits/accounts', (route) => {
    api.asked += 1
    return route.fulfill({ json: { items: api.items } })
  })
  await page.route('**/limits/accounts/*/unblock', (route) => {
    const id = route.request().url().split('/').at(-2)
    api.unblocked.push(id)
    if (api.unblockStatus !== 204) {
      return route.fulfill({ status: api.unblockStatus, json: { detail: 'This account isn’t blocked any more' } })
    }
    api.items = api.items.filter((item) => item.id !== id)
    return route.fulfill({ status: 204 })
  })
  return api
}
