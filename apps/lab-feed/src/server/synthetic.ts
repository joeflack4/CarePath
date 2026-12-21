import { TESTS, PANELS } from "./catalog.js";
import { isoToTs } from "./hl7.js";

export interface SynthPatient { mrn: string; family: string; given: string; birth: string; sex: "M" | "F" }
export const PATIENTS: SynthPatient[] = [
  { mrn: "MRN1001", family: "Rivera", given: "Mateo", birth: "20190314", sex: "M" },
  { mrn: "MRN1002", family: "Okafor", given: "Chidi", birth: "20120730", sex: "M" },
  { mrn: "MRN1003", family: "Nguyen", given: "Linh", birth: "20160102", sex: "F" },
  { mrn: "MRN1004", family: "Ross-Wu", given: "Harper", birth: "20210521", sex: "F" },
  { mrn: "MRN1005", family: "O'Neil", given: "Sam", birth: "20100909", sex: "M" },
];

export function rng(seed: number) { return () => (seed = (seed * 1664525 + 1013904223) % 4294967296) / 4294967296; }

export interface OruOptions {
  patient: SynthPatient; panel: "CBC" | "BMP"; controlId: string; filler: string; observedAt: Date; sentAt?: Date;
  values: Record<string, number | string>; status?: "F" | "C"; comment?: string;
}

const esc = (s: string) => s.replace(/\\/g, "\\E\\").replace(/\|/g, "\\F\\").replace(/\^/g, "\\S\\").replace(/&/g, "\\T\\").replace(/~/g, "\\R\\");

export function buildOru(o: OruOptions): string {
  const ts = (d: Date) => isoToTs(d.toISOString());
  const sent = o.sentAt ?? o.observedAt;
  const lines = [
    `MSH|^~\\&|LABSYS|DEMOLAB|LABFEED|DEMO|${ts(sent)}||ORU^R01^ORU_R01|${o.controlId}|P|2.5.1`,
    `PID|1||${o.patient.mrn}^^^DEMO^MR~OLD${o.patient.mrn.slice(3)}^^^LEGACY^PI||${esc(o.patient.family)}^${esc(o.patient.given)}||${o.patient.birth}|${o.patient.sex}`,
    `OBR|1||${o.filler}^DEMOLAB|${PANELS[o.panel].code}^${PANELS[o.panel].name}^LN|||${ts(o.observedAt)}`,
  ];
  let n = 1;
  for (const t of TESTS.filter(t => t.panel === o.panel)) {
    const v = o.values[t.loinc];
    if (v === undefined) continue;
    const isNum = typeof v === "number";
    lines.push(`OBX|${n++}|${isNum ? "NM" : "ST"}|${t.loinc}^${esc(t.name)}^LN||${isNum ? v : esc(String(v))}|${esc(t.unit)}|${t.low}-${t.high}||||${o.status ?? "F"}|||${ts(o.observedAt)}`);
  }
  if (o.comment) lines.push(`NTE|1||${esc(o.comment)}`);
  return lines.join("\r");
}

// Generates a plausible value, sometimes outside the reference range.
export function valueFor(loinc: string, r: () => number, abnormalChance = 0.2): number {
  const t = TESTS.find(t => t.loinc === loinc)!;
  const span = t.high - t.low;
  const abnormal = r() < abnormalChance;
  const raw = abnormal ? (r() < 0.5 ? t.low - span * (0.1 + r() * 0.4) : t.high + span * (0.1 + r() * 0.4)) : t.low + span * (0.1 + r() * 0.8);
  return Math.round(raw * 10) / 10;
}

export interface FeedItem { label: string; message: string }

// One press of the sample button: new results, a wrong value and its correction, a repeat delivery and two bad messages.
export function generateSamples(now = new Date(), r: () => number = Math.random): FeedItem[] {
  const batch = now.getTime().toString(36).toUpperCase();
  let seq = 0;
  const make = (patient: SynthPatient, panel: "CBC" | "BMP", values: OruOptions["values"], extra: Partial<OruOptions> = {}) =>
    buildOru({ patient, panel, controlId: `SMP${batch}${++seq}`, filler: `S${batch}${seq}`, observedAt: now, values, ...extra });
  const panelFor = (patient: SynthPatient, panel: "CBC" | "BMP") =>
    make(patient, panel, Object.fromEntries(TESTS.filter(t => t.panel === panel).map(t => [t.loinc, valueFor(t.loinc, r)])));
  const first = Math.floor(r() * PATIENTS.length);
  const [a, b, c] = [0, 1, 2].map(i => PATIENTS[(first + i) % PATIENTS.length]);
  const cbc = panelFor(a, "CBC");
  return [
    { label: "CBC", message: cbc },
    { label: "BMP", message: panelFor(b, "BMP") },
    { label: "potassium typed wrong", message: make(c, "BMP", { "2823-3": 6.8 }, { filler: `S${batch}K` }) },
    { label: "malformed: non-numeric value", message: make(a, "CBC", { "718-7": 13.1 }).replace("|13.1|", "|abc|") },
    { label: "corrected potassium (C)", message: make(c, "BMP", { "2823-3": 4.3 }, { filler: `S${batch}K`, status: "C" }) },
    { label: "duplicate of the first", message: cbc },
    { label: "malformed: unknown test code", message: make(b, "CBC", { "718-7": 13.1 }).replace("718-7", "99999-9") },
    { label: "CBC", message: panelFor(c, "CBC") },
  ];
}

// A scripted feed: normal results over several days, plus the messy cases a real feed produces.
export function generateFeed(now = new Date(), seed = 42): FeedItem[] {
  const r = rng(seed);
  const items: FeedItem[] = [];
  let seq = 1;
  const id = () => `MSG${now.getTime().toString(36).toUpperCase()}${String(seq++).padStart(4, "0")}`;
  const day = 86400000;
  for (let d = 6; d >= 0; d--) {
    for (const patient of PATIENTS) {
      for (const panel of ["CBC", "BMP"] as const) {
        if (r() < 0.45) continue;
        const observedAt = new Date(now.getTime() - d * day - Math.floor(r() * 6) * 3600000 - 1800000);
        const values: Record<string, number> = {};
        for (const t of TESTS.filter(t => t.panel === panel)) values[t.loinc] = valueFor(t.loinc, r);
        items.push({ label: `${panel} ${patient.mrn} day -${d}`, message: buildOru({ patient, panel, controlId: id(), filler: `F${100000 + seq}`, observedAt, sentAt: new Date(now.getTime() - 2000 - Math.floor(r() * 60000)), values }) });
      }
    }
  }
  const p = PATIENTS[0], t = new Date(now.getTime() - 3600000), sentAt = new Date(now.getTime() - 2000);
  // A result that is later corrected
  const filler = "FCORR1";
  items.push({ label: "original result", message: buildOru({ patient: p, panel: "BMP", controlId: id(), filler, observedAt: t, sentAt, values: { "2823-3": 6.9, "2951-2": 139 } }) });
  items.push({ label: "corrected result (C)", message: buildOru({ patient: p, panel: "BMP", controlId: id(), filler, observedAt: t, sentAt, status: "C", values: { "2823-3": 4.1 } }) });
  // Exact duplicate delivery
  const dup = buildOru({ patient: PATIENTS[2], panel: "CBC", controlId: "DUPCTL1", filler: "FDUP1", observedAt: t, sentAt, values: { "718-7": 12.9 } });
  items.push({ label: "message", message: dup }, { label: "duplicate of previous", message: dup });
  // ST value with escapes
  items.push({ label: "text result with escapes", message: buildOru({ patient: PATIENTS[3], panel: "CBC", controlId: id(), filler: "FESC1", observedAt: t, sentAt, values: { "6690-2": "Hemolyzed \\ sample | recollect" } }) });
  // Malformed messages
  const good = buildOru({ patient: p, panel: "CBC", controlId: id(), filler: "FBAD1", observedAt: t, sentAt, values: { "718-7": 13.1 } });
  items.push({ label: "malformed: non-numeric value", message: good.replace("|13.1|", "|abc|").replace(/MSG\w+/, id()) });
  items.push({ label: "malformed: unknown test code", message: buildOru({ patient: p, panel: "CBC", controlId: id(), filler: "FBAD2", observedAt: t, sentAt, values: { "718-7": 13.1 } }).replace("718-7", "99999-9") });
  items.push({ label: "malformed: missing PID", message: good.split("\r").filter(l => !l.startsWith("PID")).join("\r").replace(/MSG\w+/, id()) });
  items.push({ label: "malformed: wrong message type", message: good.replace("ORU^R01^ORU_R01", "ADT^A01").replace(/MSG\w+/, id()) });
  items.push({ label: "malformed: not HL7", message: "this is not an HL7 message" });
  return items;
}
