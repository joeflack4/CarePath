// A made-up /guidelines API for the browser tests. Its shapes follow docs/design-guidelines.md; every text in it is invented.

const long = 'The use of CPAP is covered for adults with obstructive sleep apnea. Coverage at first is limited to 12 weeks. '.repeat(6).trim()

const DOCUMENTS = [
  { id: 'ncd-240.4', collection: 'coverage', source: 'CMS', number: '240.4', title: 'CPAP Therapy for Obstructive Sleep Apnea',
    url: 'https://www.cms.gov/medicare-coverage-database/view/ncd.aspx?ncdid=226', published: '2008-03-13', version: 'Version 3', retrieved: '2026-12-20', passages: 2 },
  { id: 'uspstf-colorectal', collection: 'guideline', source: 'USPSTF', number: null, title: 'Colorectal Cancer: Screening',
    url: 'https://uspstf.ahrq.gov/uspstf/recommendation/colorectal-cancer-screening', published: '2021-05-18', version: '2021', retrieved: '2026-12-20', passages: 1 },
  { id: 'elsewhere', collection: 'guideline', source: 'CDC', number: null, title: 'A page with a bad address',
    url: 'https://cdc.gov.example.com/page', published: null, version: '1', retrieved: '2026-12-20', passages: 1 },
]

const passage = (document, n, section, text) => {
  const { id, passages: _, ...rest } = document
  return { ...rest, n, id: `${id}#${n}`, document_id: id, section, text, score: 1 / n }
}

export const PASSAGES = [
  passage(DOCUMENTS[0], 1, 'Indications and limitations', long),
  passage(DOCUMENTS[0], 2, 'Trial period', '<img src=x onerror="alert(1)"> A sleep test comes first.'),
]

const answer = (question) => {
  const answered = !question.includes('dollars')
  return {
    id: 'answer-1', question, answered,
    sentences: answered ? [
      { text: 'Medicare covers CPAP for adults with sleep apnea. [1]', passages: [1] },
      { text: 'At first it is limited to 12 weeks, after a sleep test.', passages: [1, 2] },
    ] : [],
    passages: answered ? PASSAGES : [],
    reason: answered ? null : 'The passages say when it is covered, but give no price.',
    trace: [
      { node: 'decide', seconds: 0.8, summary: 'Asked for one search.', detail: {} },
      { node: 'look_up', seconds: 0.3, summary: 'Found 2 passages.', detail: { tool: 'search_coverage', arguments: { query: 'CPAP' },
        found: [{ id: 'ncd-240.4#1', title: 'CPAP Therapy', section: 'Trial period', score: 0.82 }] } },
      { node: 'check', seconds: 0.01, summary: 'Checked.', detail: { passed: answered, problems: answered ? [] : ['No price.'] } },
    ],
    model: 'made-up-model', calls: 3, cost_usd: 0.0012, seconds: 2.5, notice: 'A demo.',
  }
}

/**
 * @param options.available - Whether there is a guideline search
 * @param options.limit - Asking answers 429, as when the day's money is spent
 * @returns what the page sent
 */
export async function mockGuidelines(page, { available = true, limit = false } = {}) {
  const sent = []
  await page.route('**/api/guidelines/**', async (route) => {
    const request = route.request()
    const url = new URL(request.url())
    const path = url.pathname.replace(/^\/api\/guidelines/, '')
    const body = request.method() === 'POST' ? request.postDataJSON() : null
    sent.push({ path, body, query: Object.fromEntries(url.searchParams) })
    const reply = (json, status = 200) => route.fulfill({ status, json })

    if (path === '/status') return reply({ available })
    if (path === '/ask') {
      if (limit) return reply({ detail: 'No more questions today. Try again tomorrow.' }, 429)
      await new Promise((done) => setTimeout(done, 300))
      return reply(answer(body.question))
    }
    if (path === '/search') return reply({ passages: url.searchParams.get('q') === 'nothing' ? [] : PASSAGES })
    if (path === '/documents') return reply({ documents: DOCUMENTS, revision: '1', counts: { documents: 3, passages: 4 } })
    if (path.startsWith('/documents/')) {
      const found = DOCUMENTS.find((d) => d.id === decodeURIComponent(path.split('/')[2]))
      if (!found) return reply({ detail: 'There is no such document.' }, 404)
      return reply({ ...found, sections: [{ heading: 'Indications and limitations', text: long }, { heading: 'Trial period', text: 'A sleep test comes first.' }] })
    }
    return reply({ key: 'gk_made-up-personal-key', expires_at: '2027-01-03T17:00:00Z', url: 'https://guidelines.example.com/mcp' })
  })
  return { sent }
}
