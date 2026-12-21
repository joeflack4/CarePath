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

/**
 * Full address of an app's own page (see docs/apps.md). Apps are never under /api.
 * @param {string} path - Path starting with the app's name, such as "/lab-feed/"
 */
export function appUrl(path) {
  return new URL(`/apps${path}`, new URL(DB_API_URL, window.location.href)).href;
}

/**
 * Fetch whether the apps are running, and what the Apps page shows about them
 * @returns {Promise<{available: boolean, growthChart?: Object, labFeed?: Object}>}
 */
export async function fetchAppsStatus() {
  const response = await fetch(featureUrl('/apps/status'));

  if (!response.ok) {
    throw new Error(`Failed to fetch the apps: ${response.status} ${response.statusText}`);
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
