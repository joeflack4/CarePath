import type { DatabaseSync } from "node:sqlite";
import { Hl7Error, component, field, isoToTs, parseMessage, repeats, seg, segs, tsToIso, unescape, type Hl7Message } from "./hl7.js";
import { PANELS, byLoinc } from "./catalog.js";

export type AckCode = "AA" | "AE" | "AR";
export interface IngestResult { ack: string; ackCode: AckCode; status: "processed" | "error" | "duplicate"; error?: string; controlId: string }

class Reject extends Error { constructor(public code: AckCode, msg: string) { super(msg); } }

export function buildAck(code: AckCode, controlId: string, error?: string, req?: Hl7Message, now = new Date()): string {
  const sendApp = req ? field(seg(req, "MSH"), 3) : "";
  const sendFac = req ? field(seg(req, "MSH"), 4) : "";
  const lines = [
    `MSH|^~\\&|LABFEED|DEMO|${sendApp}|${sendFac}|${isoToTs(now.toISOString())}||ACK^R01|ACK${Date.now()}${Math.floor(Math.random() * 1000)}|P|2.5.1`,
    `MSA|${code}|${controlId}${error ? "|" + error.replace(/[|^~\\&\r\n]/g, " ").slice(0, 120) : ""}`,
  ];
  if (error) lines.push(`ERR||${code === "AR" ? "MSH" : "OBX"}|207|E|||${error.replace(/[|^~\\&\r\n]/g, " ").slice(0, 120)}`);
  return lines.join("\r");
}

interface ParsedObx { setId: string; loinc: string; name: string; valueNum: number | null; valueText: string | null; unit: string; low: number | null; high: number | null; flag: string | null; status: "F" | "C"; observedAt: string }
interface Parsed { controlId: string; messageTime: string | null; mrn: string; family: string; given: string; birth: string | null; sex: string; filler: string; panel: "CBC" | "BMP" | null; obrTime: string; obx: ParsedObx[] }

function parseRange(r: string): [number, number] | null {
  const m = /^\s*(-?\d+(?:\.\d+)?)\s*-\s*(-?\d+(?:\.\d+)?)\s*$/.exec(r);
  return m ? [Number(m[1]), Number(m[2])] : null;
}

function extract(m: Hl7Message): Parsed {
  const d = m.delims, u = (s: string) => unescape(s, d);
  const msh = seg(m, "MSH");
  const type = field(msh, 9);
  if (component(type, 1, d) !== "ORU" || component(type, 2, d) !== "R01") throw new Reject("AR", `Unsupported message type ${type || "(none)"}`);
  const controlId = field(msh, 10);
  if (!controlId) throw new Reject("AR", "MSH-10 message control id is missing");
  if (!field(msh, 12).startsWith("2.")) throw new Reject("AR", `Unsupported HL7 version ${field(msh, 12) || "(none)"}`);
  const messageTime = tsToIso(field(msh, 7));

  const pid = seg(m, "PID");
  if (!pid) throw new Reject("AE", "PID segment is missing");
  const ids = repeats(field(pid, 3), d);
  const idMr = ids.find(i => component(i, 5, d) === "MR") ?? ids[0];
  const mrn = idMr ? u(component(idMr, 1, d)) : "";
  if (!mrn) throw new Reject("AE", "PID-3 patient identifier is missing");
  const name = repeats(field(pid, 5), d)[0] ?? "";
  const bd = field(pid, 7);
  const birthIso = bd ? tsToIso(bd) : null;

  const obr = seg(m, "OBR");
  if (!obr) throw new Reject("AE", "OBR segment is missing");
  const filler = u(component(field(obr, 3), 1, d)) || u(component(field(obr, 2), 1, d));
  if (!filler) throw new Reject("AE", "OBR-3 filler order number is missing");
  const obrTime = tsToIso(field(obr, 7)) ?? tsToIso(field(obr, 14)) ?? "";
  const panelCode = component(field(obr, 4), 1, d);
  const panel = (Object.keys(PANELS) as ("CBC" | "BMP")[]).find(k => PANELS[k].code === panelCode) ?? null;

  const obx: ParsedObx[] = [];
  for (const o of segs(m, "OBX")) {
    const setId = field(o, 1);
    const cwe = field(o, 3);
    const code = u(component(cwe, 1, d)), system = component(cwe, 3, d);
    if (system && system !== "LN") throw new Reject("AE", `OBX-${setId}: unsupported coding system ${system}`);
    const def = byLoinc.get(code);
    if (!def) throw new Reject("AE", `OBX-${setId}: unknown test code ${code || "(none)"}`);
    const status = field(o, 11);
    if (status !== "F" && status !== "C") throw new Reject("AE", `OBX-${setId}: result status ${status || "(none)"} is not supported (use F or C)`);
    const type = field(o, 2), raw = u(field(o, 5));
    let valueNum: number | null = null, valueText: string | null = null;
    if (type === "NM") {
      valueNum = Number(raw);
      if (raw === "" || !Number.isFinite(valueNum)) throw new Reject("AE", `OBX-${setId}: value "${raw}" is not numeric`);
    } else if (type === "ST") valueText = raw;
    else throw new Reject("AE", `OBX-${setId}: unsupported value type ${type || "(none)"}`);
    const unit = u(component(field(o, 6), 1, d)) || def.unit;
    if (unit !== def.unit) throw new Reject("AE", `OBX-${setId}: unit ${unit} does not match expected ${def.unit} for ${code}`);
    const range = parseRange(u(field(o, 7)));
    const low = range?.[0] ?? def.low, high = range?.[1] ?? def.high;
    let flag: string | null = field(o, 8) || null;
    if (flag && !["N", "L", "H", "LL", "HH", "A"].includes(flag)) throw new Reject("AE", `OBX-${setId}: unknown abnormal flag ${flag}`);
    if (!flag && valueNum != null) flag = valueNum < low ? "L" : valueNum > high ? "H" : "N";
    const observedAt = tsToIso(field(o, 14)) ?? obrTime;
    if (!observedAt) throw new Reject("AE", `OBX-${setId}: no observation time (OBX-14 or OBR-7)`);
    obx.push({ setId, loinc: code, name: def.name, valueNum, valueText, unit, low, high, flag, status, observedAt });
  }
  if (!obx.length) throw new Reject("AE", "No OBX result segments");
  return { controlId, messageTime, mrn, family: u(component(name, 1, d)), given: u(component(name, 2, d)), birth: birthIso ? birthIso.slice(0, 10) : null, sex: field(pid, 8), filler, panel, obrTime, obx };
}

export function processMessage(db: DatabaseSync, raw: string, now = new Date()): IngestResult {
  const t0 = Date.now();
  const received = now.toISOString();
  const save = (status: IngestResult["status"], ack: AckCode, ctl: string | null, type: string | null, mt: string | null, error: string | null) =>
    Number(db.prepare(`INSERT INTO messages (control_id, message_type, message_time, received_at, processed_at, status, ack_code, error, raw) VALUES (?,?,?,?,?,?,?,?,?)`)
      .run(ctl, type, mt, received, new Date(now.getTime() + (Date.now() - t0)).toISOString(), status, ack, error, raw).lastInsertRowid);

  let msg: Hl7Message;
  try { msg = parseMessage(raw); }
  catch (e) {
    if (!(e instanceof Hl7Error)) throw e;
    save("error", "AR", null, null, null, e.message);
    return { ack: buildAck("AR", "", e.message, undefined, now), ackCode: "AR", status: "error", error: e.message, controlId: "" };
  }
  const msh = seg(msg, "MSH");
  const controlId = field(msh, 10), type = field(msh, 9);
  try {
    const p = extract(msg);
    const dup = db.prepare("SELECT id FROM messages WHERE control_id = ? AND status = 'processed'").get(p.controlId);
    if (dup) {
      save("duplicate", "AA", p.controlId, type, p.messageTime, `Duplicate of message ${(dup as any).id}`);
      return { ack: buildAck("AA", p.controlId, undefined, msg, now), ackCode: "AA", status: "duplicate", controlId: p.controlId };
    }
    db.exec("BEGIN");
    try {
      const mid = save("processed", "AA", p.controlId, type, p.messageTime, null);
      const pat = db.prepare(`INSERT INTO patients (mrn, family_name, given_name, birth_date, sex) VALUES (?,?,?,?,?)
        ON CONFLICT(mrn) DO UPDATE SET family_name=excluded.family_name, given_name=excluded.given_name, birth_date=excluded.birth_date, sex=excluded.sex RETURNING id`)
        .get(p.mrn, p.family, p.given, p.birth, p.sex) as { id: number };
      const existing = db.prepare("SELECT id, patient_id FROM orders WHERE filler_order = ?").get(p.filler) as { id: number; patient_id: number } | undefined;
      if (existing && existing.patient_id !== pat.id) throw new Reject("AE", `Order ${p.filler} belongs to a different patient`);
      const panelDef = p.panel ? PANELS[p.panel] : null;
      const orderId = existing?.id ?? Number(db.prepare("INSERT INTO orders (filler_order, patient_id, panel_code, panel_name, observed_at, message_id) VALUES (?,?,?,?,?,?)")
        .run(p.filler, pat.id, panelDef?.code ?? null, panelDef?.name ?? null, p.obrTime || p.obx[0].observedAt, mid).lastInsertRowid);
      for (const o of p.obx) {
        const cur = db.prepare("SELECT id, version FROM results WHERE order_id = ? AND loinc = ?").get(orderId, o.loinc) as { id: number; version: number } | undefined;
        if (cur && o.status === "F") throw new Reject("AE", `OBX-${o.setId}: ${o.loinc} is already final for order ${p.filler}; send status C to correct it`);
        if (cur) {
          db.prepare(`UPDATE results SET value_num=?, value_text=?, unit=?, ref_low=?, ref_high=?, flag=?, status='C', version=?, observed_at=?, message_id=? WHERE id=?`)
            .run(o.valueNum, o.valueText, o.unit, o.low, o.high, o.flag, cur.version + 1, o.observedAt, mid, cur.id);
        } else {
          db.prepare(`INSERT INTO results (order_id, patient_id, loinc, name, value_num, value_text, unit, ref_low, ref_high, flag, status, observed_at, message_id) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)`)
            .run(orderId, pat.id, o.loinc, o.name, o.valueNum, o.valueText, o.unit, o.low, o.high, o.flag, o.status, o.observedAt, mid);
        }
      }
      db.exec("COMMIT");
    } catch (e) { db.exec("ROLLBACK"); throw e; }
    return { ack: buildAck("AA", p.controlId, undefined, msg, now), ackCode: "AA", status: "processed", controlId: p.controlId };
  } catch (e) {
    if (!(e instanceof Reject)) throw e;
    save("error", e.code, controlId || null, type || null, tsToIso(field(msh, 7)), e.message);
    return { ack: buildAck(e.code, controlId, e.message, msg, now), ackCode: e.code, status: "error", error: e.message, controlId };
  }
}