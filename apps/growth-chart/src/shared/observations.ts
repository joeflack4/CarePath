import type { Measure, Sex } from "./growth.js";
import { MAX_AGE, MIN_AGE, percentileOf } from "./growth.js";

export interface RawObservation {
  resourceType?: string;
  status?: string;
  code?: { coding?: { system?: string; code?: string }[] };
  valueQuantity?: { value?: number; unit?: string; system?: string; code?: string };
  effectiveDateTime?: string;
}
export interface Point { date: string; ageYears: number; value: number; percentile: number | null; z: number | null }
export type Series = Record<Measure, Point[]>;

export const LOINC: Record<string, Measure> = { "8302-2": "height", "29463-7": "weight", "39156-5": "bmi" };
export const LOINC_CODES = Object.keys(LOINC);

// Plausibility limits after conversion to cm / kg / kg per m2
// (infants are valid records even though the CDC 2-20 charts do not cover them)
const LIMITS: Record<Measure, [number, number]> = { height: [30, 230], weight: [0.5, 300], bmi: [8, 70] };

// UCUM unit -> canonical unit conversion; returns null when the unit is unknown
export function toCanonical(measure: Measure, value: number, ucum?: string): number | null {
  const u = (ucum ?? "").trim();
  if (measure === "height") {
    if (u === "cm") return value;
    if (u === "m") return value * 100;
    if (u === "[in_i]" || u === "[in_us]") return value * 2.54;
  } else if (measure === "weight") {
    if (u === "kg") return value;
    if (u === "g") return value / 1000;
    if (u === "[lb_av]") return value * 0.45359237;
  } else if (u === "kg/m2") return value;
  return null;
}

export function ageAt(birthDate: string, date: string): number {
  return (new Date(date).getTime() - new Date(birthDate).getTime()) / (365.2425 * 86400000);
}

export interface NormalizeResult { series: Series; skipped: { reason: string; date?: string }[] }

export function normalize(observations: RawObservation[], birthDate: string, sex: Sex): NormalizeResult {
  const series: Series = { height: [], weight: [], bmi: [] };
  const skipped: NormalizeResult["skipped"] = [];
  for (const o of observations) {
    if (o.resourceType && o.resourceType !== "Observation") continue;
    if (o.status && ["entered-in-error", "cancelled"].includes(o.status)) { skipped.push({ reason: "status " + o.status, date: o.effectiveDateTime }); continue; }
    const loinc = o.code?.coding?.find(c => c.system === "http://loinc.org" && c.code && LOINC[c.code])?.code;
    if (!loinc) continue;
    const measure = LOINC[loinc];
    const q = o.valueQuantity;
    if (q?.value == null || !o.effectiveDateTime) { skipped.push({ reason: "missing value or date", date: o.effectiveDateTime }); continue; }
    const value = toCanonical(measure, q.value, q.code ?? q.unit);
    if (value == null) { skipped.push({ reason: `unknown unit ${q.code ?? q.unit}`, date: o.effectiveDateTime }); continue; }
    const [lo, hi] = LIMITS[measure];
    if (value < lo || value > hi) { skipped.push({ reason: `${measure} out of range`, date: o.effectiveDateTime }); continue; }
    const ageYears = ageAt(birthDate, o.effectiveDateTime);
    let percentile: number | null = null, z: number | null = null;
    if (ageYears >= MIN_AGE && ageYears <= MAX_AGE) ({ percentile, z } = percentileOf(measure, sex, ageYears, value));
    series[measure].push({ date: o.effectiveDateTime.slice(0, 10), ageYears, value: Math.round(value * 100) / 100, percentile, z });
  }
  for (const m of Object.keys(series) as Measure[]) series[m].sort((a, b) => a.ageYears - b.ageYears);
  return { series, skipped };
}
