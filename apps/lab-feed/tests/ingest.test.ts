import { beforeEach, describe, expect, it } from "vitest";
import type { DatabaseSync } from "node:sqlite";
import { openDb } from "../src/server/db";
import { processMessage } from "../src/server/ingest";
import { buildOru, PATIENTS } from "../src/server/synthetic";
import { toFhirObservation, validateObservation, type ResultRow } from "../src/server/fhir";

let db: DatabaseSync;
beforeEach(() => { db = openDb(":memory:"); });
const t = new Date("2024-03-05T10:00:00Z");
const msg = (over: Partial<Parameters<typeof buildOru>[0]> = {}) =>
  buildOru({ patient: PATIENTS[1], panel: "CBC", controlId: "C1", filler: "F1", observedAt: t, sentAt: new Date(t.getTime() + 30000), values: { "718-7": 9.8, "6690-2": 8.0 }, ...over });
const count = (sql: string) => (db.prepare(sql).get() as { n: number }).n;

describe("ingest", () => {
  it("stores a valid message and returns AA", () => {
    const r = processMessage(db, msg(), new Date(t.getTime() + 35000));
    expect(r.ackCode).toBe("AA");
    expect(r.ack).toMatch(/^MSH\|.*ACK\^R01.*\rMSA\|AA\|C1/s);
    expect(count("SELECT COUNT(*) n FROM results")).toBe(2);
    const hgb = db.prepare("SELECT * FROM results WHERE loinc = '718-7'").get() as any;
    expect(hgb.flag).toBe("L"); // 9.8 g/dL is below 11.5
    expect(db.prepare("SELECT mrn FROM patients").get()).toEqual({ mrn: "MRN1002" });
  });
  it("acknowledges duplicates without storing results twice", () => {
    processMessage(db, msg());
    const r = processMessage(db, msg());
    expect(r.status).toBe("duplicate"); expect(r.ackCode).toBe("AA");
    expect(count("SELECT COUNT(*) n FROM results")).toBe(2);
    expect(count("SELECT COUNT(*) n FROM messages WHERE status='duplicate'")).toBe(1);
  });
  it("applies a corrected result and keeps one row per test", () => {
    processMessage(db, msg());
    const r = processMessage(db, msg({ controlId: "C2", status: "C", values: { "718-7": 12.0 } }));
    expect(r.ackCode).toBe("AA");
    const row = db.prepare("SELECT * FROM results WHERE loinc = '718-7'").get() as any;
    expect(row).toMatchObject({ value_num: 12, status: "C", version: 2, flag: "N" });
    expect(count("SELECT COUNT(*) n FROM results")).toBe(2);
  });
  it("rejects a second final result for the same order", () => {
    processMessage(db, msg());
    const r = processMessage(db, msg({ controlId: "C2", values: { "718-7": 12.0 } }));
    expect(r.ackCode).toBe("AE"); expect(r.error).toMatch(/already final/);
    expect(count("SELECT COUNT(*) n FROM messages WHERE status='error'")).toBe(1);
    expect((db.prepare("SELECT value_num v FROM results WHERE loinc='718-7'").get() as any).v).toBe(9.8);
  });
  it.each([
    ["non-numeric value", (m: string) => m.replace("|9.8|", "|abc|"), "AE", /not numeric/],
    ["unknown test", (m: string) => m.replace("718-7", "99999-9"), "AE", /unknown test code/],
    ["missing PID", (m: string) => m.split("\r").filter(l => !l.startsWith("PID")).join("\r"), "AE", /PID/],
    ["wrong unit", (m: string) => m.replace("|g/dL|", "|mg/dL|"), "AE", /unit/],
    ["wrong type", (m: string) => m.replace("ORU^R01^ORU_R01", "ADT^A01"), "AR", /Unsupported message type/],
    ["no control id", (m: string) => m.replace("|C1|", "||"), "AR", /control id/],
    ["garbage", () => "not hl7", "AR", /MSH/],
  ])("NAKs malformed message: %s", (_n, mutate, code, re) => {
    const r = processMessage(db, mutate(msg()));
    expect(r.ackCode).toBe(code);
    expect(r.ack).toMatch(new RegExp(`MSA\\|${code}\\|`));
    expect(r.ack).toMatch(/\rERR\|/);
    expect(r.error).toMatch(re);
    expect(count("SELECT COUNT(*) n FROM results")).toBe(0);
    expect(count("SELECT COUNT(*) n FROM messages WHERE status='error'")).toBe(1);
  });
  it("stores text results unescaped, using the escaped patient name", () => {
    processMessage(db, msg({ values: { "6690-2": "Hemolyzed | recollect" } }));
    expect((db.prepare("SELECT value_text v FROM results").get() as any).v).toBe("Hemolyzed | recollect");
    processMessage(db, msg({ patient: PATIENTS[4], controlId: "C9", filler: "F9" }));
    expect((db.prepare("SELECT family_name f FROM patients WHERE mrn='MRN1005'").get() as any).f).toBe("O'Neil");
  });
  it("maps results to valid FHIR Observations with LOINC", () => {
    processMessage(db, msg());
    const row = db.prepare("SELECT * FROM results WHERE loinc = '718-7'").get() as unknown as ResultRow;
    const o = toFhirObservation(row);
    expect(o).toMatchObject({ resourceType: "Observation", status: "final", code: { coding: [{ system: "http://loinc.org", code: "718-7" }] },
      valueQuantity: { value: 9.8, unit: "g/dL", code: "g/dL" }, interpretation: [{ coding: [{ code: "L" }] }] });
    expect(validateObservation(o)).toEqual([]);
    expect(validateObservation({ ...o, status: "weird", valueString: "x" }).length).toBe(2);
  });
});