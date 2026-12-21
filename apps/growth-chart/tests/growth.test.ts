import { describe, expect, it } from "vitest";
import { curve, lmsAt, normalCdf, percentileOf, valueAtZ, zScore } from "../src/shared/growth";
import { ageAt, normalize, toCanonical } from "../src/shared/observations";
import { band, parentSummary } from "../src/shared/wording";

describe("percentile math", () => {
  it("matches standard normal CDF values", () => {
    expect(normalCdf(0)).toBeCloseTo(0.5, 6);
    expect(normalCdf(1.6449)).toBeCloseTo(0.95, 3);
    expect(normalCdf(-1.8808)).toBeCloseTo(0.03, 3);
  });
  it("puts the median at the 50th percentile", () => {
    const { percentile } = percentileOf("height", "female", 10, lmsAt("height", "female", 10).M);
    expect(percentile).toBeCloseTo(50, 5);
  });
  it("round-trips z-score and value for L != 0", () => {
    const lms = lmsAt("weight", "male", 7.3);
    expect(zScore(valueAtZ(1.2, lms), lms)).toBeCloseTo(1.2, 8);
  });
  it("round-trips with L = 0", () => {
    const lms = { L: 0, M: 20, S: 0.1 };
    expect(zScore(valueAtZ(-0.7, lms), lms)).toBeCloseTo(-0.7, 8);
  });
  it("orders curves and rejects ages outside 2-20", () => {
    const [p3, p50, p97] = [3, 50, 97].map(p => curve("bmi", "male", p)[10].value);
    expect(p3).toBeLessThan(p50); expect(p50).toBeLessThan(p97);
    expect(() => lmsAt("height", "male", 1.5)).toThrow(RangeError);
  });
  it("gives a plausible 97th percentile height for a 10 year old boy", () => {
    expect(curve("height", "male", 97).find(p => p.age === 10)!.value).toBeGreaterThan(145);
  });
});

describe("normalization", () => {
  const ob = (code: string, value: number | undefined, unit: string, date: string, status = "final") => ({
    resourceType: "Observation", status, code: { coding: [{ system: "http://loinc.org", code }] },
    valueQuantity: value == null ? undefined : { value, code: unit }, effectiveDateTime: date,
  });
  it("keeps infant records (found with the live sandbox): plausible but outside the charts, so no percentile", () => {
    const r = normalize([ob("8302-2", 48, "cm", "2014-02-01"), ob("29463-7", 3.4, "kg", "2014-02-01")], "2014-01-20", "female");
    expect(r.skipped).toHaveLength(0);
    expect(r.series.height[0]).toMatchObject({ value: 48, percentile: null });
    expect(r.series.weight).toHaveLength(1);
  });
  it("converts UCUM units", () => {
    expect(toCanonical("height", 45, "[in_i]")).toBeCloseTo(114.3);
    expect(toCanonical("weight", 100, "[lb_av]")).toBeCloseTo(45.36, 1);
    expect(toCanonical("weight", 20000, "g")).toBe(20);
    expect(toCanonical("height", 1, "furlong")).toBeNull();
  });
  it("skips bad records and keeps good ones", () => {
    const birth = "2014-01-01";
    const r = normalize([
      ob("8302-2", 120, "cm", "2020-01-01"),
      ob("8302-2", 999, "cm", "2020-01-01"),
      ob("29463-7", 20, "kg", "2020-01-01", "entered-in-error"),
      ob("29463-7", undefined, "kg", "2020-01-01"),
      ob("8302-2", 5, "furlong", "2020-01-01"),
      ob("8867-4", 80, "/min", "2020-01-01"),
      ob("8302-2", 80, "cm", "2015-06-01"), // age 1.4: kept but no percentile
    ], birth, "female");
    expect(r.series.height).toHaveLength(2);
    expect(r.series.height[0].percentile).toBeNull();
    expect(r.series.height[1].percentile).toBeGreaterThan(30);
    expect(r.skipped).toHaveLength(4);
    expect(ageAt("2014-01-01", "2020-01-01")).toBeCloseTo(6, 1);
  });
});

describe("parent wording", () => {
  it("is fixed and uses bands", () => {
    expect(band(50).label).toBe("Typical range");
    expect(band(99).label).toBe("Above the 97th percentile");
    expect(parentSummary("height", 52.2, "2024-01-01")).toContain("about the 52nd percentile");
    expect(parentSummary("weight", null, "2024-01-01")).toContain("outside the ages 2 to 20");
  });
});
