import fs from "node:fs";
import { describe, expect, it } from "vitest";
import { MAX_AGE, MIN_AGE, Z_FOR_PERCENTILE, lmsAt, percentileOf, valueAtZ, type Measure, type Sex } from "../src/shared/growth";

// The CDC files carry their own published percentile columns (P3..P97). Computing them from L, M, S
// with our code and matching them proves both the bundled data and the maths.
const FILES: Record<Measure, string> = { height: "statage.csv", weight: "wtage.csv", bmi: "bmiagerev.csv" };
const PCTS = [3, 5, 10, 25, 50, 75, 85, 90, 95, 97];

function load(measure: Measure) {
  const lines = fs.readFileSync(new URL(`../data/cdc/${FILES[measure]}`, import.meta.url), "utf8").split(/\r?\n/).filter(Boolean);
  const header = lines[0].split(",");
  return lines.slice(1).filter(l => !l.startsWith("Sex,")).map(l => {
    const f = l.split(",");
    const row: Record<string, number> = {};
    header.forEach((h, i) => (row[h] = Number(f[i])));
    return row;
  });
}

describe.each(["height", "weight", "bmi"] as Measure[])("CDC %s-for-age", measure => {
  const rows = load(measure).filter(r => r.Agemos >= MIN_AGE * 12 && r.Agemos <= MAX_AGE * 12);
  it("has both sexes covering 24 to 240 months", () => {
    for (const sex of [1, 2]) {
      const ages = rows.filter(r => r.Sex === sex).map(r => r.Agemos);
      expect(Math.min(...ages)).toBe(24); expect(Math.max(...ages)).toBe(240);
    }
  });
  it("reproduces every published percentile column on every row (P3 to P97, both sexes)", () => {
    for (const r of rows) {
      const sex: Sex = r.Sex === 1 ? "male" : "female";
      const lms = lmsAt(measure, sex, r.Agemos / 12);
      for (const p of PCTS) {
        if (!(`P${p}` in r)) continue;
        expect(valueAtZ(Z_FOR_PERCENTILE[p], lms)).toBeCloseTo(r[`P${p}`], 3);
      }
    }
  });
  it("turns published percentile values back into those percentiles", () => {
    for (const r of rows.filter((_, i) => i % 7 === 0)) {
      const sex: Sex = r.Sex === 1 ? "male" : "female";
      for (const p of PCTS) {
        if (!(`P${p}` in r)) continue;
        expect(percentileOf(measure, sex, r.Agemos / 12, r[`P${p}`]).percentile).toBeCloseTo(p, 1);
      }
    }
  });
  it("interpolates between rows and rejects ages outside 2 to 20", () => {
    const a = lmsAt(measure, "male", 10), b = lmsAt(measure, "male", 10 + 1 / 12), mid = lmsAt(measure, "male", 10 + 1 / 24);
    expect(mid.M).toBeGreaterThan(Math.min(a.M, b.M) - 1e-9); expect(mid.M).toBeLessThan(Math.max(a.M, b.M) + 1e-9);
    expect(() => lmsAt(measure, "male", 1.99)).toThrow(RangeError);
    expect(() => lmsAt(measure, "female", 20.1)).toThrow(RangeError);
  });
});

describe("known values", () => {
  it("matches the CDC statage row for boys at 24 months (median 86.45 cm)", () => {
    const lms = lmsAt("height", "male", 2);
    expect(lms.M).toBeCloseTo(86.4522, 3);
    expect(percentileOf("height", "male", 2, 86.4522).percentile).toBeCloseTo(50, 2);
    expect(valueAtZ(Z_FOR_PERCENTILE[97], lms)).toBeCloseTo(93.0227, 2);
  });
  it("puts an adult-size 20 year old at sensible percentiles", () => {
    expect(percentileOf("height", "male", 20, 176.85).percentile).toBeCloseTo(50, 1);
    expect(percentileOf("weight", "female", 20, 90).percentile).toBeGreaterThan(90);
  });
});