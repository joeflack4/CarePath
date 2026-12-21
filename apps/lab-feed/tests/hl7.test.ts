import { describe, expect, it } from "vitest";
import { Hl7Error, component, field, parseMessage, repeats, seg, tsToIso, unescape } from "../src/server/hl7";
import { buildOru, PATIENTS } from "../src/server/synthetic";

const sample = buildOru({ patient: PATIENTS[4], panel: "CBC", controlId: "C1", filler: "F1", observedAt: new Date("2024-03-05T10:20:30Z"), values: { "718-7": 12.5, "6690-2": "a|b\\c" } });

describe("HL7 parser", () => {
  it("parses segments and numbers fields like the spec", () => {
    const m = parseMessage(sample);
    expect(field(seg(m, "MSH"), 10)).toBe("C1");
    expect(component(field(seg(m, "MSH"), 9), 2, m.delims)).toBe("R01");
    expect(m.segments.filter(s => s.name === "OBX")).toHaveLength(2);
  });
  it("handles repeats and escapes", () => {
    const m = parseMessage(sample);
    const ids = repeats(field(seg(m, "PID"), 3), m.delims);
    expect(ids).toHaveLength(2);
    expect(component(ids[0], 5, m.delims)).toBe("MR");
    const obx = m.segments.filter(s => s.name === "OBX")[0];
    expect(unescape(field(obx, 5), m.delims)).toBe("a|b\\c");
    expect(unescape("A\\T\\B\\S\\C\\R\\D\\E\\\\F\\", m.delims)).toBe("A&B^C~D\\|");
  });
  it("converts timestamps with offsets", () => {
    expect(tsToIso("20240305102030")).toBe("2024-03-05T10:20:30.000Z");
    expect(tsToIso("20240305102030-0500")).toBe("2024-03-05T15:20:30.000Z");
    expect(tsToIso("2024")).toBe("2024-01-01T00:00:00.000Z");
    expect(tsToIso("garbage")).toBeNull();
  });
  it("rejects non-HL7 input", () => {
    expect(() => parseMessage("hello")).toThrow(Hl7Error);
    expect(() => parseMessage("MSH|^")).toThrow(Hl7Error);
  });
});