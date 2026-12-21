import crypto from "node:crypto";

export interface SmartConfig { authorization_endpoint: string; token_endpoint: string }
export interface Pending { state: string; verifier: string; iss: string; config: SmartConfig; clientId: string; redirectUri: string; launch?: string }
export interface Tokens { accessToken: string; expiresAt: number; scope: string; patient?: string }

export type Fetch = (url: string | URL, init?: RequestInit) => Promise<Response>;

export const b64url = (b: Buffer) => b.toString("base64url");
export const newVerifier = () => b64url(crypto.randomBytes(48));
export const challengeFor = (v: string) => b64url(crypto.createHash("sha256").update(v).digest());

// Each scope is requested for a reason; keep this list in step with the README.
export function scopesFor(isEhrLaunch: boolean) {
  return [
    isEhrLaunch ? "launch" : "launch/patient", // receive the patient context from the EHR or the picker
    "patient/Patient.read",                     // name, sex and birth date (needed for age and sex-specific curves)
    "patient/Observation.read",                 // height, weight and BMI vital signs
  ].join(" ");
}

export async function discover(iss: string, fetchFn: Fetch = fetch): Promise<SmartConfig> {
  const res = await fetchFn(iss.replace(/\/$/, "") + "/.well-known/smart-configuration", { headers: { accept: "application/json" } });
  if (!res.ok) throw new Error(`SMART discovery failed (${res.status})`);
  const c = (await res.json()) as SmartConfig;
  if (!c.authorization_endpoint || !c.token_endpoint) throw new Error("SMART configuration is missing endpoints");
  return c;
}

export function authorizeUrl(p: Pending, scope: string) {
  const u = new URL(p.config.authorization_endpoint);
  const q = u.searchParams;
  q.set("response_type", "code"); q.set("client_id", p.clientId); q.set("redirect_uri", p.redirectUri);
  q.set("scope", scope); q.set("state", p.state); q.set("aud", p.iss);
  q.set("code_challenge", challengeFor(p.verifier)); q.set("code_challenge_method", "S256");
  if (p.launch) q.set("launch", p.launch);
  return u.toString();
}

export async function exchangeCode(p: Pending, code: string, fetchFn: Fetch = fetch): Promise<Tokens> {
  const res = await fetchFn(p.config.token_endpoint, {
    method: "POST",
    headers: { "content-type": "application/x-www-form-urlencoded", accept: "application/json" },
    body: new URLSearchParams({ grant_type: "authorization_code", code, redirect_uri: p.redirectUri, client_id: p.clientId, code_verifier: p.verifier }),
  });
  const body: any = await res.json().catch(() => ({}));
  if (!res.ok || !body.access_token) throw new Error(`Token request failed: ${body.error_description ?? body.error ?? res.status}`);
  return { accessToken: body.access_token, expiresAt: Date.now() + (body.expires_in ?? 3600) * 1000, scope: body.scope ?? "", patient: body.patient };
}
