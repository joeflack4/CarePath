// Synthetic SMART authorization server + FHIR R4 server so the demo runs offline.
// Launch tokens double as scenario switches: a patient id, or "denied" / "noscope" / "expired".
import { Router, json, urlencoded } from "express";
import crypto from "node:crypto";
import { lmsAt, valueAtZ } from "../shared/growth.js";
import { ExpiringMap } from "./expiring.js";

export interface MockPatient { id: string; name: string; gender: "male" | "female"; birthDate: string }

const iso = (d: Date) => d.toISOString().slice(0, 10);
const yearsAgo = (y: number) => new Date(Date.now() - y * 365.2425 * 86400000);

export function mockPatients(): MockPatient[] {
  return [
    { id: "demo-girl", name: "Avery Example", gender: "female", birthDate: iso(yearsAgo(14.3)) },
    { id: "demo-boy", name: "Jordan Sample", gender: "male", birthDate: iso(yearsAgo(9.6)) },
  ];
}

// Deterministic synthetic vitals that follow the patient's own CDC percentile band (with a gentle wobble), plus messy records.
export function mockObservations(p: MockPatient) {
  const out: any[] = [];
  const birth = new Date(p.birthDate).getTime();
  // z-score tracks: girl a little above the median, boy a little below it
  const z0 = p.gender === "female" ? { h: 0.35, w: 0.45 } : { h: -0.2, w: -0.1 };
  const heightAt = (age: number) => valueAtZ(z0.h + 0.2 * Math.sin(age * 1.3), lmsAt("height", p.gender, age));
  const weightAt = (age: number) => valueAtZ(z0.w + 0.25 * Math.cos(age * 1.1), lmsAt("weight", p.gender, age));
  const obs = (code: string, display: string, value: number, unit: string, date: Date, extra: object = {}) => ({
    resourceType: "Observation", id: crypto.randomUUID(), status: "final",
    category: [{ coding: [{ system: "http://terminology.hl7.org/CodeSystem/observation-category", code: "vital-signs" }] }],
    code: { coding: [{ system: "http://loinc.org", code, display }] },
    subject: { reference: `Patient/${p.id}` },
    effectiveDateTime: date.toISOString(),
    valueQuantity: { value, unit, system: "http://unitsofmeasure.org", code: unit },
    ...extra,
  });
  const maxAge = (Date.now() - birth) / (365.2425 * 86400000);
  for (let age = 2.1; age < maxAge; age += 0.7) {
    const d = new Date(birth + age * 365.2425 * 86400000);
    const h = heightAt(age), w = weightAt(age);
    const bmi = w / (h / 100) ** 2;
    out.push(obs("8302-2", "Body height", Math.round(h * 10) / 10, "cm", d));
    out.push(obs("29463-7", "Body weight", Math.round(w * 10) / 10, "kg", d));
    out.push(obs("39156-5", "Body mass index", Math.round(bmi * 10) / 10, "kg/m2", d));
  }
  // Messy records the app must handle
  const d1 = new Date(birth + 5.5 * 365.2425 * 86400000);
  // The patient's own height and weight at that age, recorded in inches and pounds (exercises unit conversion)
  out.push(obs("8302-2", "Body height", Math.round(heightAt(5.5) / 2.54 * 10) / 10, "[in_i]", d1));
  out.push(obs("29463-7", "Body weight", Math.round(weightAt(5.5) / 0.45359237 * 10) / 10, "[lb_av]", d1));
  out.push(obs("8302-2", "Body height", 999, "cm", d1)); // out of range
  out.push(obs("29463-7", "Body weight", 20, "kg", d1, { status: "entered-in-error" }));
  out.push(obs("8302-2", "Body height", 120, "cm", d1, { valueQuantity: undefined })); // missing value
  out.push(obs("8867-4", "Heart rate", 80, "/min", d1)); // not requested
  return out;
}

export interface MockOptions { baseUrl: string; pageSize?: number; codeTtlMs?: number; tokenTtlMs?: number; maxEntries?: number }

// Authorization codes and access tokens are kept in memory only, so they expire and are capped like sessions.
export const CODE_TTL_MS = 5 * 60 * 1000;
export const TOKEN_TTL_MS = 60 * 60 * 1000;
export const MAX_MOCK_ENTRIES = 1000;

export function mockRouter({ baseUrl, pageSize = 12, codeTtlMs = CODE_TTL_MS, tokenTtlMs = TOKEN_TTL_MS, maxEntries = MAX_MOCK_ENTRIES }: MockOptions) {
  const r = Router();
  const patients = mockPatients();
  const codes = new ExpiringMap<{ launch: string; challenge: string; redirect: string; scope: string; clientId: string }>(codeTtlMs, maxEntries);
  const tokens = new ExpiringMap<{ patient: string; scope: string }>(tokenTtlMs, maxEntries);
  const fhir = `${baseUrl}/mock/fhir`;

  r.get("/fhir/.well-known/smart-configuration", (_q, res) => {
    res.json({
      authorization_endpoint: `${baseUrl}/mock/auth/authorize`,
      token_endpoint: `${baseUrl}/mock/auth/token`,
      code_challenge_methods_supported: ["S256"],
      capabilities: ["launch-ehr", "launch-standalone", "client-public", "context-ehr-patient"],
    });
  });

  r.get("/auth/authorize", (q, res) => {
    const { redirect_uri, state, launch = "", code_challenge, code_challenge_method, scope = "", client_id = "" } = q.query as Record<string, string>;
    if (!redirect_uri || code_challenge_method !== "S256" || !code_challenge) return void res.status(400).send("PKCE S256 required");
    // Only this app's own callback: otherwise the public mock would be an open redirect.
    if (redirect_uri !== `${baseUrl}/callback`) return void res.status(400).send("Unknown redirect_uri");
    const back = new URL(redirect_uri);
    back.searchParams.set("state", state);
    if (launch === "denied") {
      back.searchParams.set("error", "access_denied");
      back.searchParams.set("error_description", "The user denied the request");
      return void res.redirect(back.toString());
    }
    const code = crypto.randomBytes(16).toString("hex");
    codes.set(code, { launch, challenge: code_challenge, redirect: redirect_uri, scope, clientId: client_id });
    back.searchParams.set("code", code);
    res.redirect(back.toString());
  });

  r.post("/auth/token", urlencoded({ extended: false, limit: "10kb" }), json({ limit: "10kb" }), (q, res) => {
    const b = q.body as Record<string, string>;
    const entry = codes.get(String(b.code));
    codes.delete(String(b.code));
    if (b.grant_type !== "authorization_code" || !entry || entry.redirect !== b.redirect_uri) return void res.status(400).json({ error: "invalid_grant" });
    const verifierHash = crypto.createHash("sha256").update(b.code_verifier ?? "").digest("base64url");
    if (verifierHash !== entry.challenge) return void res.status(400).json({ error: "invalid_grant", error_description: "PKCE verification failed" });
    let scope = entry.scope.replace(/\blaunch(\/patient)?\b/, "").replace(/\s+/g, " ").trim();
    if (entry.launch === "noscope") scope = scope.replace("patient/Observation.read", "").trim();
    const patient = patients.some(p => p.id === entry.launch) ? entry.launch : patients[0].id;
    const access = crypto.randomBytes(24).toString("hex");
    tokens.set(access, { patient, scope });
    res.json({ access_token: access, token_type: "Bearer", expires_in: entry.launch === "expired" ? 1 : 3600, scope, patient });
  });

  const auth = (q: any, res: any) => {
    const t = tokens.get((q.headers.authorization ?? "").replace(/^Bearer /, ""));
    if (!t) { res.status(401).json({ resourceType: "OperationOutcome", issue: [{ severity: "error", code: "login" }] }); return null; }
    return t;
  };

  r.get("/fhir/Patient/:id", (q, res) => {
    if (!auth(q, res)) return;
    const p = patients.find(x => x.id === q.params.id);
    if (!p) return void res.status(404).json({ resourceType: "OperationOutcome", issue: [{ severity: "error", code: "not-found" }] });
    res.json({ resourceType: "Patient", id: p.id, name: [{ given: [p.name.split(" ")[0]], family: p.name.split(" ")[1] }], gender: p.gender, birthDate: p.birthDate });
  });

  r.get("/fhir/Observation", (q, res) => {
    const t = auth(q, res); if (!t) return;
    if (!t.scope.includes("patient/Observation.read")) return void res.status(403).json({ resourceType: "OperationOutcome", issue: [{ severity: "error", code: "forbidden" }] });
    const patient = String(q.query.patient ?? "");
    const p = patients.find(x => x.id === patient);
    if (!p || patient !== t.patient) return void res.status(403).json({ resourceType: "OperationOutcome", issue: [{ severity: "error", code: "forbidden" }] });
    const wanted = String(q.query.code ?? "").split(",").map(c => c.replace("http://loinc.org|", "")).filter(Boolean);
    const all = mockObservations(p).filter(o => !wanted.length || wanted.includes(o.code.coding[0].code));
    const offset = Number(q.query._offset ?? 0);
    const page = all.slice(offset, offset + pageSize);
    const next = offset + pageSize < all.length ? `${fhir}/Observation?patient=${patient}&code=${encodeURIComponent(wanted.join(","))}&_offset=${offset + pageSize}` : null;
    res.json({
      resourceType: "Bundle", type: "searchset", total: all.length,
      link: [{ relation: "self", url: fhir }, ...(next ? [{ relation: "next", url: next }] : [])],
      entry: page.map(resource => ({ resource })),
    });
  });
  return r;
}
