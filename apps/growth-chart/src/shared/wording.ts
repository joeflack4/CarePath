import type { Measure } from "./growth.js";

export interface Band { label: string; text: string }
// Fixed, reviewable wording. No generated text, no diagnosis.
export function band(p: number): Band {
  if (p < 3) return { label: "Below the 3rd percentile", text: "is smaller than most children of the same age and sex" };
  if (p < 85) return { label: "Typical range", text: "is within the range seen in most children of the same age and sex" };
  if (p < 97) return { label: "Above typical range", text: "is larger than most children of the same age and sex" };
  return { label: "Above the 97th percentile", text: "is larger than almost all children of the same age and sex" };
}
const NAMES: Record<Measure, string> = { height: "Height", weight: "Weight", bmi: "BMI" };
export function parentSummary(measure: Measure, percentile: number | null, date: string): string {
  if (percentile == null) return `${NAMES[measure]} on ${date} is outside the ages 2 to 20 covered by this chart.`;
  const p = Math.round(percentile);
  return `${NAMES[measure]} on ${date}: about the ${p}${suffix(p)} percentile. This ${band(percentile).text}.`;
}
function suffix(n: number) {
  const t = n % 100; if (t >= 11 && t <= 13) return "th";
  return ({ 1: "st", 2: "nd", 3: "rd" } as Record<number, string>)[n % 10] ?? "th";
}
export const DISCLAIMER =
  "Demo only, using synthetic data, not for clinical use. Percentiles use the CDC 2000 growth charts. Talk to your child's care team about any questions.";
