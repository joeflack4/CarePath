// A made-up help assistant: the API's answer, and tiny stand-ins for the scripts that the agent service makes.
const WIDGET = `customElements.define('multipaas-help', class extends HTMLElement {
  connectedCallback() {
    this.style.cssText = 'position:fixed;right:18px;bottom:18px;display:flex;gap:4px'
    this.innerHTML = '<button type="button">Open the help assistant</button><button type="button">Hide the assistant</button>'
    this.lastElementChild.onclick = () => this.dispatchEvent(new CustomEvent('help-hide', { bubbles: true, composed: true }))
  }
})`

const shows = (tag, words) => `customElements.define('${tag}', class extends HTMLElement {
  static observedAttributes = ['article', 'anchor', 'staff']
  connectedCallback() { this.show() }
  attributeChangedCallback() { this.show() }
  show() { this.textContent = ${words} }
})`

const SCRIPTS = {
  'widget.js': WIDGET,
  'pages.js': shows('multipaas-help-pages', "`Guide: ${this.getAttribute('article') || 'contents'} ${this.getAttribute('anchor') || ''}`"),
  'desk.js': shows('multipaas-help-desk', "`Desk of ${this.getAttribute('staff')}`"),
}

export async function mockHelp(page, { enabled = true } = {}) {
  await page.route('**/api/help/config', (route) => route.fulfill({ json: enabled ? { enabled, app: 'Test', suggestions: [] } : { enabled } }))
  await page.route('**/api/help/static/*', (route) =>
    route.fulfill({ contentType: 'text/javascript', body: SCRIPTS[new URL(route.request().url()).pathname.split('/').at(-1)] }))
}
