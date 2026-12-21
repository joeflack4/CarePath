// LMS growth math using the official CDC 2000 growth chart tables (ages 2-20 years),
// generated into cdc-data.ts from the CSVs in data/cdc. Not for clinical use.
import { CDC_LMS } from "./cdc-data.js";

export type Sex = "male" | "female";
export type Measure = "height" | "weight" | "bmi";
export interface Lms { L: number; M: number; S: number }

export const MIN_AGE = 2;
// The tables run to 240 months (BMI to 240.5). Older ages are rejected, not extrapolated.
export const MAX_AGE = 20;
export const PERCENTILES = [3, 10, 25, 50, 75, 90, 97];

const lerp = (a: number, b: number, t: number) => a + (b - a) * t;

// Linear interpolation of L, M and S between table rows (the method CDC documents).
export function lmsAt(measure: Measure, sex: Sex, ageYears: number): Lms {
  if (!(ageYears >= MIN_AGE && ageYears <= MAX_AGE)) throw new RangeError(`age ${ageYears} outside ${MIN_AGE}-${MAX_AGE}`);
  const rows = CDC_LMS[measure][sex];
  const months = ageYears * 12;
  let lo = 0, hi = rows.length - 1;
  while (hi - lo > 1) {
    const mid = (lo + hi) >> 1;
    if (rows[mid][0] <= months) lo = mid; else hi = mid;
  }
  const [a0, L0, M0, S0] = rows[lo], [a1, L1, M1, S1] = rows[hi];
  const f = a1 === a0 ? 0 : Math.min(1, Math.max(0, (months - a0) / (a1 - a0)));
  return { L: lerp(L0, L1, f), M: lerp(M0, M1, f), S: lerp(S0, S1, f) };
}

// Abramowitz-Stegun 7.1.26 erf approximation (max error ~1.5e-7)
function erf(x: number): number {
  const s = Math.sign(x); x = Math.abs(x);
  const t = 1 / (1 + 0.3275911 * x);
  const y = 1 - (((((1.061405429 * t - 1.453152027) * t) + 1.421413741) * t - 0.284496736) * t + 0.254829592) * t * Math.exp(-x * x);
  return s * y;
}
export const normalCdf = (z: number) => 0.5 * (1 + erf(z / Math.SQRT2));

export function zScore(value: number, { L, M, S }: Lms): number {
  return Math.abs(L) < 1e-9 ? Math.log(value / M) / S : (Math.pow(value / M, L) - 1) / (L * S);
}
export function valueAtZ(z: number, { L, M, S }: Lms): number {
  return Math.abs(L) < 1e-9 ? M * Math.exp(S * z) : M * Math.pow(1 + L * S * z, 1 / L);
}
export function percentileOf(measure: Measure, sex: Sex, ageYears: number, value: number) {
  const z = zScore(value, lmsAt(measure, sex, ageYears));
  return { z, percentile: normalCdf(z) * 100 };
}

// z-scores of the standard percentile curves (as used for the CDC files' own P3..P97 columns)
export const Z_FOR_PERCENTILE: Record<number, number> = {
  3: -1.880793608, 5: -1.644853627, 10: -1.281551566, 25: -0.67448975, 50: 0,
  75: 0.67448975, 85: 1.036433389, 90: 1.281551566, 95: 1.644853627, 97: 1.880793608,
};
export function curve(measure: Measure, sex: Sex, pct: number, step = 0.1) {
  const pts: { age: number; value: number }[] = [];
  const n = Math.round((MAX_AGE - MIN_AGE) / step);
  for (let i = 0; i <= n; i++) {
    const age = Math.min(MAX_AGE, MIN_AGE + i * step);
    pts.push({ age, value: valueAtZ(Z_FOR_PERCENTILE[pct], lmsAt(measure, sex, age)) });
  }
  return pts;
}
