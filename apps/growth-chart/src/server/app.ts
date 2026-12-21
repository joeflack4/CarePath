import express from "express";
import crypto from "node:crypto";
import path from "node:path";
import fs from "node:fs";
import { fileURLToPath } from "node:url";
import { mockRouter } from "./mock.js";
import { authorizeUrl, discover, exchangeCode, newVerifier, scopesFor, type Fetch, type Pending, type Tokens } from "./smart.js";
import { ExpiringMap } from "./expiring.js";
import { errorResponses, publicBasics } from "./security.js";
import { LOINC_CODES, normalize, type RawObservation } from "../shared/observations.js";
import type { Sex } from "../shared/growth.js";

export interface AppOptions {
  /** Public address of this app (browser-facing), with its sub-path if it has one. Controls the redirect URI, the Secure cookie flag and the mock server's URLs. */
  appUrl: string;
  clientId: string;
  allowedIss?: string[];
  /** Where this process can reach itself. The server calls its own mock server here instead of through the public address. */
  internalUrl?: string;
  sessionTtlMs?: number;
  maxSessions?: number;
}
interface Session { pending?: Pending; tokens?: Tokens; iss?: string }

export const SESSION_TTL_MS = 60 * 60 * 1000;
export const MAX_SESSIONS = 1000;
// Its own name, because browsers share cookies between ports on localhost
const SESSION_COOKIE = "growth_app_session";
const FETCH_TIMEOUT_MS = 10_000;
const LIVE_ISS = "https://launch.smarthealthit.org/";
const SANDBOX_EMPTY_LAUNCH = "e30";

function cookies(h?: string) {
  // Browsers send the cookie with the most specific path first. Reversed, so that one wins over a same-named cookie from "/".
  return Object.fromEntries((h ?? "").split(";").map(c => c.trim().split("=")).filter(p => p[0]).map(([k, ...v]) => [k, v.join("=")]).reverse());
}

export function createApp(options: AppOptions) {
  const opts = { ...options, appUrl: options.appUrl.replace(/\/+$/, "") };
  const internalUrl = (options.internalUrl ?? opts.appUrl).replace(/\/+$/, "");
  const basePath = new URL(opts.appUrl).pathname.replace(/\/$/, ""); // "" at the root, else like "/apps/growth-chart"
  const secure = opts.appUrl.startsWith("https://");
  const ttl = opts.sessionTtlMs ?? SESSION_TTL_MS;
  const app = express();
  publicBasics(app);
  // Old sessions expire; the oldest are dropped first when the cap is reached, so bots cannot fill memory.
  const sessions = new ExpiringMap<Session>(ttl, opts.maxSessions ?? MAX_SESSIONS);
  // Calls to our own mock server go straight to this process, not out through the public proxy.
  const ownFetch: Fetch = (url, init) => fetch(String(url).startsWith(opts.appUrl + "/mock/") ? internalUrl + String(url).slice(opts.appUrl.length) : url, { signal: AbortSignal.timeout(FETCH_TIMEOUT_MS), ...init });
  const mockIss = `${opts.appUrl}/mock/fhir`;
  const allowed = (iss: string) => iss === mockIss || iss.startsWith(LIVE_ISS) || (opts.allowedIss ?? []).some(a => iss.startsWith(a));
  const redirectUri = `${opts.appUrl}/callback`;

  function session(req: express.Request, res: express.Response, create = false): Session | undefined {
    let sid = cookies(req.headers.cookie)[SESSION_COOKIE];
    if (!sid || !sessions.get(sid)) {
      if (!create) return undefined;
      sid = crypto.randomBytes(24).toString("hex");
      sessions.set(sid, {});
      // HttpOnly keeps the session id away from page scripts; tokens never leave the server.
      res.setHeader("Set-Cookie", `${SESSION_COOKIE}=${sid}; HttpOnly; SameSite=Lax; Path=${basePath}/; Max-Age=${Math.ceil(ttl / 1000)}${secure ? "; Secure" : ""}`);
    }
    return sessions.get(sid);
  }
  // Only a code goes in the address. The page has the wording, so a made-up link can't put its own text on it.
  const fail = (res: express.Response, code: string) => res.redirect(`${basePath}/?error=${encodeURIComponent(code)}`);

  app.use("/mock", mockRouter({ baseUrl: opts.appUrl }));

  // SMART launch. EHR launch: ?iss=...&launch=...  Standalone launch: ?iss=... only.
  // The shortcut iss=mock points at the built-in synthetic server.
  app.get("/launch", async (req, res) => {
    let iss = String(req.query.iss ?? "");
    if (iss === "mock") iss = mockIss;
    if (!iss) return fail(res, "missing_iss");
    if (!allowed(iss)) return fail(res, "iss_not_allowed");
    const launch = req.query.launch ? String(req.query.launch) : undefined;
    try {
      const config = await discover(iss, ownFetch);
      const s = session(req, res, true)!;
      s.tokens = undefined;
      s.pending = { state: crypto.randomBytes(16).toString("hex"), verifier: newVerifier(), iss, config, clientId: opts.clientId, redirectUri, launch };
      // Quirk of the public SMART sandbox: even a standalone launch must carry a `launch` value holding
      // its (empty) launch options, base64url of "{}". Without it the sandbox answers "Invalid launch options".
      const authLaunch = launch ?? (iss.startsWith(LIVE_ISS) ? SANDBOX_EMPTY_LAUNCH : undefined);
      res.redirect(authorizeUrl({ ...s.pending, launch: authLaunch }, scopesFor(!!launch)));
    } catch {
      fail(res, "discovery_failed");
    }
  });

  app.get("/callback", async (req, res) => {
    const s = session(req, res);
    const p = s?.pending;
    if (!s || !p) return fail(res, "no_session");
    if (req.query.state !== p.state) return fail(res, "state_mismatch");
    s.pending = undefined;
    if (req.query.error) return fail(res, String(req.query.error));
    try {
      const tokens = await exchangeCode(p, String(req.query.code ?? ""), ownFetch);
      if (!tokens.scope.includes("Observation.read")) return fail(res, "missing_scope");
      if (!tokens.patient) return fail(res, "no_patient");
      s.tokens = tokens; s.iss = p.iss;
      res.redirect(`${basePath}/`);
    } catch {
      fail(res, "token_failed");
    }
  });

  app.get("/api/session", (req, res) => {
    const s = session(req, res);
    const active = !!s?.tokens && s.tokens.expiresAt > Date.now();
    res.json({ authenticated: active, expired: !!s?.tokens && !active, mockIss: "mock" });
  });

  app.post("/api/logout", (req, res) => {
    const sid = cookies(req.headers.cookie)[SESSION_COOKIE]; if (sid) sessions.delete(sid);
    res.setHeader("Set-Cookie", `${SESSION_COOKIE}=; HttpOnly; SameSite=Lax; Path=${basePath}/; Max-Age=0${secure ? "; Secure" : ""}`);
    res.status(204).end();
  });

  async function fhirGet(s: Session, url: string) {
    const r = await ownFetch(url, { headers: { authorization: `Bearer ${s.tokens!.accessToken}`, accept: "application/fhir+json" } });
    if (r.status === 401) throw Object.assign(new Error("expired"), { status: 401 });
    if (r.status === 403) throw Object.assign(new Error("forbidden"), { status: 403 });
    if (!r.ok) throw Object.assign(new Error(`FHIR server returned ${r.status}`), { status: 502 });
    return (await r.json()) as any;
  }

  app.get("/api/growth", async (req, res) => {
    const s = session(req, res);
    if (!s?.tokens) return void res.status(401).json({ error: "not_authenticated" });
    if (s.tokens.expiresAt <= Date.now()) return void res.status(401).json({ error: "session_expired" });
    const iss = s.iss!.replace(/\/$/, "");
    try {
      const patient = await fhirGet(s, `${iss}/Patient/${s.tokens.patient}`);
      if (!patient.birthDate || !["male", "female"].includes(patient.gender)) return void res.status(422).json({ error: "incomplete_patient", message: "Patient needs a birth date and a male/female sex to plot growth percentiles." });
      const raw: RawObservation[] = [];
      let url: string | null = `${iss}/Observation?patient=${s.tokens.patient}&category=vital-signs&code=${encodeURIComponent(LOINC_CODES.map(c => "http://loinc.org|" + c).join(","))}&_count=50`;
      for (let page = 0; url && page < 50; page++) {
        const bundle = await fhirGet(s, url);
        for (const e of bundle.entry ?? []) raw.push(e.resource);
        const next: string | undefined = bundle.link?.find((l: any) => l.relation === "next")?.url;
        // Only follow paging links that stay on the same FHIR server
        url = next && next.startsWith(iss) ? next : null;
      }
      const { series, skipped } = normalize(raw, patient.birthDate, patient.gender as Sex);
      const n = patient.name?.[0];
      res.json({
        patient: { id: patient.id, name: [n?.given?.join(" "), n?.family].filter(Boolean).join(" ") || "Unknown", sex: patient.gender, birthDate: patient.birthDate },
        series, skipped, fetched: raw.length,
      });
    } catch (e: any) {
      const status = e.status ?? 502;
      // Only our own deliberate messages are shown; anything unexpected gets a fixed text.
      res.status(status).json({ error: status === 401 ? "session_expired" : status === 403 ? "missing_scope" : "fhir_error", message: e.status ? e.message : "The FHIR request failed." });
    }
  });

  // Runs from src/server (tsx) or from dist/server (built): find the built web files either way.
  const here = path.dirname(fileURLToPath(import.meta.url));
  const dist = path.basename(path.dirname(here)) === "dist" ? path.resolve(here, "../web") : path.resolve(here, "../../dist/web");
  if (fs.existsSync(dist)) app.use(express.static(dist));
  else app.get("/", (_q, res) => res.type("text").send("Web app not built. Run `npm run build`, or use `npm run dev:web` (http://localhost:5173)."));
  errorResponses(app);
  return app;
}
