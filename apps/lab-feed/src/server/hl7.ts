// Minimal HL7 v2 parser: segments, fields, repeats, components, escapes.
export interface Delims { field: string; comp: string; rep: string; esc: string; sub: string }
export interface Segment { name: string; fields: string[] } // fields[0] is the first field AFTER the segment name
export interface Hl7Message { delims: Delims; segments: Segment[] }

export class Hl7Error extends Error {}

export function parseMessage(raw: string): Hl7Message {
  const text = raw.replace(/^\uFEFF/, "").trim();
  if (!text.startsWith("MSH") || text.length < 8) throw new Hl7Error("Message does not start with an MSH segment");
  const field = text[3];
  const [enc] = text.slice(4).split(field, 1);
  if (enc.length < 4) throw new Hl7Error("MSH-2 encoding characters are missing");
  const delims: Delims = { field, comp: enc[0], rep: enc[1], esc: enc[2], sub: enc[3] };
  const segments = text.split(/\r\n|\r|\n/).filter(Boolean).map(line => {
    const parts = line.split(field);
    const name = parts.shift()!;
    // MSH-1 is the field separator itself, so shift MSH fields to keep HL7 numbering: fields[n-1] = MSH-n
    if (name === "MSH") return { name, fields: [field, ...parts] };
    return { name, fields: parts };
  });
  return { delims, segments };
}

export const seg = (m: Hl7Message, name: string) => m.segments.find(s => s.name === name);
export const segs = (m: Hl7Message, name: string) => m.segments.filter(s => s.name === name);

// 1-based HL7 field number
export const field = (s: Segment | undefined, n: number) => s?.fields[n - 1] ?? "";

export function repeats(value: string, d: Delims) { return value ? value.split(d.rep) : []; }
export function component(value: string, n: number, d: Delims) { return value.split(d.comp)[n - 1] ?? ""; }

export function unescape(value: string, d: Delims): string {
  if (!value.includes(d.esc)) return value;
  const map: Record<string, string> = { F: d.field, S: d.comp, R: d.rep, E: d.esc, T: d.sub };
  return value.replace(new RegExp(`\\${d.esc}([FSRET])\\${d.esc}|\\${d.esc}X([0-9A-Fa-f]+)\\${d.esc}|\\${d.esc}\\.br\\${d.esc}`, "g"), (_m, c, hex) =>
    c ? map[c] : hex ? String.fromCharCode(...(hex.match(/../g) ?? []).map((h: string) => parseInt(h, 16))) : "\n");
}

// HL7 timestamp (YYYY[MM[DD[HH[MM[SS[.S+]]]]]][+/-ZZZZ]) to ISO-8601 UTC. No offset means UTC.
export function tsToIso(ts: string): string | null {
  const m = /^(\d{4})(\d{2})?(\d{2})?(\d{2})?(\d{2})?(\d{2})?(?:\.\d+)?([+-]\d{4})?$/.exec(ts.trim());
  if (!m) return null;
  const [, y, mo = "01", d = "01", h = "00", mi = "00", s = "00", tz] = m;
  const t = Date.parse(`${y}-${mo}-${d}T${h}:${mi}:${s}Z`);
  if (Number.isNaN(t)) return null;
  const off = tz ? (tz[0] === "-" ? -1 : 1) * (Number(tz.slice(1, 3)) * 60 + Number(tz.slice(3, 5))) : 0;
  return new Date(t - off * 60000).toISOString();
}

export function isoToTs(iso: string): string { return iso.replace(/[-:T]/g, "").slice(0, 14); }