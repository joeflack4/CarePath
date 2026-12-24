// Every call to the APIs goes through request(), which adds the session and notices when it has ended.

// Local defaults. Builds for a deployment set these: "/api" when the APIs share the page's address (Cloud Run),
// full URLs when they're separate services (AWS).
// Remove trailing slashes from URLs to prevent double-slash issues
const DB_API_URL = (import.meta.env.VITE_DB_API_URL || 'http://localhost:8001').replace(/\/+$/, '');
const CHAT_API_URL = (import.meta.env.VITE_CHAT_API_URL || 'http://localhost:8002').replace(/\/+$/, '');

// The session is a cookie that scripts can't read. That only works when the page and the API share an address
export const SAME_ADDRESS = new URL(DB_API_URL, window.location.href).origin === window.location.origin;

// With separate addresses, the page keeps the session id for this browser tab and sends it itself
const TOKEN_KEY = 'carepath_session';

let round = 0; // Counts sign-ins and sign-outs, so a late answer to an earlier session is ignored
let onRefused = () => {};

/** Be told the status when a request of the current session is refused: 401 (it has ended) or 403 (not yours). */
export function whenRefused(callback) {
  onRefused = callback;
}

function keepToken(token) {
  if (SAME_ADDRESS) return;
  if (token) sessionStorage.setItem(TOKEN_KEY, token);
  else sessionStorage.removeItem(TOKEN_KEY);
}

const FALLBACKS = { 401: 'Your session has ended', 403: 'You can only open your own record', 404: 'Not found' };

/**
 * Call an API route as the signed-in person
 * @param {string} url - Full address, from featureUrl()
 * @param {Object} [options] - Options for fetch, plus `json` for a body to send and `giveUpAfter` in milliseconds
 * @returns {Promise<any>} The answer, or null if it's empty. Errors carry `status` (0 if the server didn't answer)
 */
export async function request(url, { json, headers, giveUpAfter, ...options } = {}) {
  const asked = round;
  const token = SAME_ADDRESS ? null : sessionStorage.getItem(TOKEN_KEY);
  let response;
  let body = null;
  const patience = new AbortController();
  const timer = giveUpAfter && setTimeout(() => patience.abort(), giveUpAfter);
  try {
    response = await fetch(url, {
      ...options,
      signal: patience.signal,
      headers: {
        ...(json !== undefined && { 'Content-Type': 'application/json' }),
        ...(token && { Authorization: `Bearer ${token}` }),
        ...headers,
      },
      ...(json !== undefined && { body: JSON.stringify(json) }),
    });
    if (response.ok && response.status !== 204) body = await response.json(); // This can get lost on the way too
  } catch (cause) {
    throw Object.assign(new Error('The server did not answer', { cause }), { status: 0 });
  } finally {
    clearTimeout(timer);
  }
  if (response.ok) return body;

  const { status } = response;
  const { detail } = await response.json().catch(() => ({}));
  if ((status === 401 || status === 403) && asked === round) onRefused(status);
  // The assistant says in plain words that its model is busy (503) or that the account has to wait (429)
  const words = typeof detail === 'string' ? detail : [429, 503].includes(status) && detail?.error;
  const message = words || FALLBACKS[status] || 'The server had a problem';
  // The account's limit also says where it stands. The limits per minute and per day don't
  throw Object.assign(new Error(message), { status, usage: detail?.usage });
}

/** Full address of a feature's API route (see docs/adding-a-feature.md), such as "/lab-feed/report" */
export function featureUrl(path, params = {}) {
  const query = new URLSearchParams(Object.entries(params).filter(([, value]) => value != null)).toString();
  return DB_API_URL + path + (query && `?${query}`);
}

/** Who is signed in: {signed_in, role, patient} */
export async function fetchMe() {
  const me = await request(featureUrl('/auth/me'));
  if (!me.signed_in) keepToken(null);
  return me;
}

/** The patients that the sign-in page offers */
export async function fetchSignInPatients() {
  return (await request(featureUrl('/auth/options'))).patients;
}

/** @param {{role: string, mrn?: string}} who */
export async function signIn(who) {
  const { session: token, ...me } = await request(featureUrl('/auth/login'), { method: 'POST', json: who });
  round += 1;
  keepToken(token);
  return me;
}

export async function signOut() {
  await request(featureUrl('/auth/logout'), { method: 'POST' });
  forgetSession();
}

/** Drop this page's side of the session */
export function forgetSession() {
  round += 1;
  keepToken(null);
}

/** Every patient, for the admin */
export async function fetchPatients() {
  return (await request(featureUrl('/patient-record/patients'))).items;
}

/** Sample lab messages exist for the children in the demo only */
export const hasSamples = (mrn) => mrn.startsWith('MRN');

/**
 * Have the server send synthetic lab messages through its own listener
 * @param {string} [mrn] - Only for this child. Without it, a mixed batch
 */
export function sendSamples(mrn) {
  return request(featureUrl('/lab-feed/samples', { patient: mrn }), { method: 'POST' });
}

/**
 * Conversations with the assistant, the last used first. A patient always gets their own
 * @param {{patientMrn?: string, skip?: number, limit?: number}} options - Without patientMrn, the admin gets everyone's
 * @returns {Promise<{items: Array, total: number, skip: number, limit: number}>}
 */
export function fetchChatLogs({ patientMrn, skip = 0, limit = 10 } = {}) {
  return request(featureUrl('/chat-logs', { patient_mrn: patientMrn, skip, limit }));
}

/** One conversation, with every question in it */
export function fetchChatLog(conversationId) {
  return request(featureUrl(`/chat-logs/${encodeURIComponent(conversationId)}`));
}

/**
 * The LLM modes this deployment allows
 * @returns {Promise<{default: string, allowed: string[]}>}
 */
export function fetchLlmModes() {
  return request(`${CHAT_API_URL}/llm-modes`);
}

/** Where the account stands with its limit on questions: {usage}, which is null if there is none */
export function fetchLimits() {
  return request(featureUrl('/limits/me'));
}

// The server gives up on its model after 30 s (HF_TIMEOUT_SECONDS), so no answer comes after this
const CHAT_GIVE_UP_MS = 45_000;

/**
 * Ask the assistant a question about a patient
 * @param {string|null} llmMode - For the admin only. Without it, the server's default
 * @param {string|null} conversationId - The conversation to go on with. Without it, a new one starts
 * @returns {Promise<{trace_id: string, patient_mrn: string, query: string, llm_mode: string, response: string, conversation_id: string,
 *   turn: number|null, turns_left: number|null}>}
 */
export function submitChat(patientMrn, query, llmMode = null, conversationId = null) {
  return request(`${CHAT_API_URL}/triage`, {
    method: 'POST',
    giveUpAfter: CHAT_GIVE_UP_MS,
    json: { patient_mrn: patientMrn, query, ...(conversationId && { conversation_id: conversationId }), ...(llmMode !== null && { llm_mode: llmMode }) },
  });
}
