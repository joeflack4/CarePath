// API Service Layer for CarePath Frontend

// Local defaults. Builds for a deployment set these: "/api" when the APIs share the page's address (Cloud Run),
// full URLs when they're separate services (AWS).
// Remove trailing slashes from URLs to prevent double-slash issues
const DB_API_URL = (import.meta.env.VITE_DB_API_URL || 'http://localhost:8001').replace(/\/+$/, '');
const CHAT_API_URL = (import.meta.env.VITE_CHAT_API_URL || 'http://localhost:8002').replace(/\/+$/, '');

/**
 * Full address of a feature's API route (see docs/adding-a-feature.md)
 * @param {string} path - Path starting with the feature's name, such as "/lab-feed/messages"
 */
export function featureUrl(path) {
  return DB_API_URL + path;
}

// The growth chart's session is a cookie, which only works when the page and the API share an address
export const SAME_ADDRESS = new URL(DB_API_URL, window.location.href).origin === window.location.origin;

/**
 * Have the server send synthetic lab messages through its own listener
 * @param {string} [mrn] - Only for this child. Without it, a mixed batch
 */
export async function sendSamples(mrn) {
  const response = await fetch(`${DB_API_URL}/lab-feed/samples${mrn ? `?patient=${encodeURIComponent(mrn)}` : ''}`, {
    method: 'POST',
  });
  if (!response.ok) {
    const { detail } = await response.json().catch(() => ({}));
    throw new Error(typeof detail === 'string' ? detail : 'The samples could not be sent');
  }
  return response.json();
}

/**
 * Fetch all chat logs from db-api
 * @param {Object} options - Query options
 * @param {number} options.skip - Number of items to skip (default: 0)
 * @param {number} options.limit - Number of items to return (default: 10)
 * @returns {Promise<{items: Array, total: number, skip: number, limit: number}>}
 */
export async function fetchChatLogs({ skip = 0, limit = 10 } = {}) {
  const response = await fetch(
    `${DB_API_URL}/chat-logs?skip=${skip}&limit=${limit}`
  );

  if (!response.ok) {
    throw new Error(`Failed to fetch chat logs: ${response.status} ${response.statusText}`);
  }

  return response.json();
}

/**
 * Fetch the LLM modes this deployment allows from chat-api
 * @returns {Promise<{default: string, allowed: string[]}>}
 */
export async function fetchLlmModes() {
  const response = await fetch(`${CHAT_API_URL}/llm-modes`);

  if (!response.ok) {
    throw new Error(`Failed to fetch LLM modes: ${response.status} ${response.statusText}`);
  }

  return response.json();
}

/**
 * Submit a chat query to chat-api
 * @param {string} patientMrn - Patient MRN
 * @param {string} query - User's question
 * @param {string|null} llmMode - Optional LLM mode (defaults to server's DEFAULT_LLM_MODE if not provided)
 * @returns {Promise<{trace_id: string, patient_mrn: string, query: string, llm_mode: string, response: string, conversation_id: string}>}
 */
export async function submitChat(patientMrn, query, llmMode = null) {
  const body = {
    patient_mrn: patientMrn,
    query: query,
  };

  // Only include llm_mode if explicitly provided
  if (llmMode !== null) {
    body.llm_mode = llmMode;
  }

  const response = await fetch(`${CHAT_API_URL}/triage`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
    },
    body: JSON.stringify(body),
  });

  if (response.status === 429) {
    const { detail } = await response.json();
    throw new Error(detail);
  }

  if (!response.ok) {
    throw new Error(`Failed to submit chat: ${response.status} ${response.statusText}`);
  }

  return response.json();
}

/**
 * A page of past conversations, for one patient or, for the admin, everyone
 * @param {Object} options
 * @param {string|null} options.patientMrn - Only this patient's. A patient always gets their own
 */
export async function fetchHistory({ patientMrn = null, skip = 0, limit = 10 } = {}) {
  const query = new URLSearchParams({ skip, limit, ...(patientMrn && { patient_mrn: patientMrn }) });
  const response = await fetch(`${DB_API_URL}/chat-logs?${query}`);

  if (!response.ok) {
    throw new Error(`Failed to fetch chat logs: ${response.status} ${response.statusText}`);
  }

  return response.json();
}
