import express from "express";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import type { DatabaseSync } from "node:sqlite";
import { toFhirObservation, toFhirPatient, validateObservation, type PatientRow, type ResultRow } from "./fhir.js";
import { TESTS } from "./catalog.js";
import { MAX_MESSAGES } from "./db.js";
import type { SampleSender } from "./samples.js";
import { errorResponses, publicBasics } from "./security.js";

const outcome = (code: string, text: string) => ({ resourceType: "OperationOutcome", issue: [{ severity: "error", code, diagnostics: text }] });

/** `sendSamples` starts sending a batch, or says how long to wait. Without it there is no sample button. */
export function createApi(db: DatabaseSync, sendSamples?: SampleSender) {
  const app = express();
  publicBasics(app);

  // Read-only FHIR R4 subset: Patient read, Observation search by patient (and optionally code, date range).
  app.get("/fhir/Patient/:id", (req, res) => {
    const p = db.prepare("SELECT * FROM patients WHERE id = ?").get(req.params.id) as PatientRow | undefined;
    if (!p) return void res.status(404).type("application/fhir+json").json(outcome("not-found", "Patient not found"));
    res.type("application/fhir+json").json(toFhirPatient(p));
  });

  app.get("/fhir/Observation", (req, res) => {
    const patient = String(req.query.patient ?? "").replace(/^Patient\//, "");
    if (!/^\d+$/.test(patient)) return void res.status(400).type("application/fhir+json").json(outcome("required", "Search parameter patient is required (Observation?patient=<id>)"));
    const code = req.query.code ? String(req.query.code).replace("http://loinc.org|", "") : null;
    const count = Math.min(Number(req.query._count ?? 100) || 100, 500);
    const rows = db.prepare(`SELECT r.*, o.filler_order FROM results r JOIN orders o ON o.id = r.order_id
      WHERE r.patient_id = ? AND (? IS NULL OR r.loinc = ?) ORDER BY r.observed_at DESC, r.id DESC LIMIT ?`).all(patient, code, code, count) as unknown as ResultRow[];
    const entries = rows.map(toFhirObservation);
    const bad = entries.flatMap(o => validateObservation(o).map(e => `Observation/${o.id}: ${e}`));
    if (bad.length) return void res.status(500).type("application/fhir+json").json(outcome("invalid", bad.join("; ")));
    res.type("application/fhir+json").json({
      resourceType: "Bundle", type: "searchset", total: entries.length,
      entry: entries.map(resource => ({ fullUrl: `${req.protocol}://${req.get("host")}${req.baseUrl}/fhir/Observation/${resource.id}`, resource })),
    });
  });

  app.get("/api/patients", (_req, res) => {
    res.json(db.prepare(`SELECT p.id, p.mrn, p.family_name, p.given_name, p.birth_date, p.sex,
        COUNT(r.id) AS results, SUM(CASE WHEN r.flag IS NOT NULL AND r.flag <> 'N' THEN 1 ELSE 0 END) AS abnormal
      FROM patients p LEFT JOIN results r ON r.patient_id = p.id GROUP BY p.id ORDER BY p.family_name, p.given_name`).all());
  });

  app.get("/api/tests", (_req, res) => res.json(TESTS.map(t => ({ loinc: t.loinc, name: t.name, unit: t.unit, panel: t.panel }))));

  app.get("/api/results", (req, res) => {
    const patient = Number(req.query.patient);
    if (!patient) return void res.status(400).json({ error: "patient is required" });
    const loinc = req.query.loinc ? String(req.query.loinc) : null;
    res.json(db.prepare(`SELECT r.id, r.loinc, r.name, r.value_num, r.value_text, r.unit, r.ref_low, r.ref_high, r.flag, r.status, r.version, r.observed_at
      FROM results r WHERE r.patient_id = ? AND (? IS NULL OR r.loinc = ?) ORDER BY r.observed_at`).all(patient, loinc, loinc));
  });

  // Feed health, all computed in SQL.
  app.get("/api/feed-report", (_req, res) => {
    const totals = db.prepare("SELECT status, COUNT(*) AS n FROM messages GROUP BY status").all() as { status: string; n: number }[];
    const timing = db.prepare(`SELECT
        ROUND(AVG((julianday(received_at) - julianday(message_time)) * 86400), 1) AS avg_delay_s,
        ROUND(MAX((julianday(received_at) - julianday(message_time)) * 86400), 1) AS max_delay_s,
        ROUND(AVG((julianday(processed_at) - julianday(received_at)) * 86400000), 1) AS avg_processing_ms,
        MAX(received_at) AS last_received
      FROM messages WHERE message_time IS NOT NULL`).get();
    const hourly = db.prepare(`SELECT strftime('%Y-%m-%dT%H:00:00Z', received_at) AS hour,
        COUNT(*) AS total, SUM(status = 'processed') AS processed, SUM(status = 'error') AS errors, SUM(status = 'duplicate') AS duplicates
      FROM messages GROUP BY hour ORDER BY hour DESC LIMIT 24`).all();
    const topErrors = db.prepare(`SELECT error, ack_code, COUNT(*) AS n, MAX(received_at) AS last_seen FROM messages
      WHERE status = 'error' GROUP BY error, ack_code ORDER BY n DESC, last_seen DESC LIMIT 10`).all();
    const recent = db.prepare(`SELECT id, control_id, message_type, received_at, status, ack_code, error FROM messages ORDER BY id DESC LIMIT 15`).all();
    const t = Object.fromEntries(totals.map(r => [r.status, r.n]));
    res.json({ totals: { processed: t.processed ?? 0, error: t.error ?? 0, duplicate: t.duplicate ?? 0, all: totals.reduce((a, r) => a + r.n, 0) }, timing, hourly, topErrors, recent, maxMessages: MAX_MESSAGES });
  });

  // Takes no input: the messages are made here, so visitors can't put their own text in the feed.
  if (sendSamples) app.post("/api/sample-messages", (_req, res) => {
    const batch = sendSamples();
    if ("retryAfterS" in batch) res.status(429).set("Retry-After", String(batch.retryAfterS)).json(batch);
    else res.status(202).json(batch);
  });

  app.get("/api/health", (_req, res) => { db.prepare("SELECT 1").get(); res.json({ ok: true }); });

  // Runs from src/server (tsx) or from dist/server (built): find the built web files either way.
  const here = path.dirname(fileURLToPath(import.meta.url));
  const dist = path.basename(path.dirname(here)) === "dist" ? path.resolve(here, "../web") : path.resolve(here, "../../dist/web");
  if (fs.existsSync(dist)) app.use(express.static(dist));
  else app.get("/", (_q, res) => res.type("text").send("Dashboard not built. Run `npm run build`, or `npm run dev:web` (http://localhost:5174)."));
  errorResponses(app);
  return app;
}
