import { afterAll, beforeAll, describe, expect, it } from "vitest";
import net from "node:net";
import type { Server } from "node:http";
import { openDb } from "../src/server/db";
import { createApi } from "../src/server/api";
import { CR, EB, SB, frame, startMllp } from "../src/server/mllp";
import { buildOru, generateFeed, PATIENTS } from "../src/server/synthetic";

let mllp: net.Server, http: Server, base = "", port = 0;
beforeAll(async () => {
  const db = openDb(":memory:");
  mllp = await startMllp(db, 0);
  port = (mllp.address() as net.AddressInfo).port;
  http = createApi(db).listen(0);
  await new Promise(r => http.once("listening", r));
  base = `http://localhost:${(http.address() as net.AddressInfo).port}`;
});
afterAll(() => { mllp.close(); http.close(); });

function send(messages: Buffer): Promise<string[]> {
  return new Promise((resolve, reject) => {
    const expected = messages.filter(b => b === EB).length;
    const s = net.connect(port, "127.0.0.1"); let buf = "";
    s.on("data", d => {
      buf += d.toString();
      const acks = buf.split(String.fromCharCode(EB, CR)).filter(x => x.includes(String.fromCharCode(SB)));
      if (acks.length >= expected) { s.end(); resolve(acks.map(a => a.slice(a.indexOf(String.fromCharCode(SB)) + 1))); }
    });
    s.on("error", reject);
    s.write(messages);
  });
}

describe("MLLP to dashboard API", () => {
  it("ACKs a message and exposes it through the FHIR and report endpoints", async () => {
    const m = buildOru({ patient: PATIENTS[2], panel: "BMP", controlId: "E2E1", filler: "FE1", observedAt: new Date(Date.now() - 60000), values: { "2823-3": 5.6, "2951-2": 140 } });
    const [ack] = await send(frame(m));
    expect(ack).toMatch(/MSA\|AA\|E2E1/);
    const patients = await (await fetch(`${base}/api/patients`)).json();
    const p = patients.find((x: any) => x.mrn === "MRN1003");
    expect(p.results).toBe(2); expect(p.abnormal).toBe(1);
    const bundle = await (await fetch(`${base}/fhir/Observation?patient=${p.id}&code=2823-3`)).json();
    expect(bundle.total).toBe(1);
    expect(bundle.entry[0].resource.interpretation[0].coding[0].code).toBe("H");
    expect(bundle.entry[0].resource.valueQuantity.value).toBe(5.6);
    expect((await fetch(`${base}/fhir/Observation`)).status).toBe(400);
    expect((await fetch(`${base}/fhir/Patient/${p.id}`).then(r => r.json())).name[0].family).toBe("Nguyen");
  });
  it("handles split packets and several messages in one packet", async () => {
    const a = frame(buildOru({ patient: PATIENTS[0], panel: "CBC", controlId: "E2E2", filler: "FE2", observedAt: new Date(), values: { "718-7": 13 } }));
    const b = frame(buildOru({ patient: PATIENTS[0], panel: "CBC", controlId: "E2E3", filler: "FE3", observedAt: new Date(), values: { "718-7": 14 } }));
    const acks = await send(Buffer.concat([a, b]));
    expect(acks.map(x => /MSA\|(\w+)\|(\w+)/.exec(x)!.slice(1).join(":"))).toEqual(["AA:E2E2", "AA:E2E3"]);
  });
  it("processes the whole synthetic feed and reports errors in the SQL feed report", async () => {
    const feed = generateFeed(new Date(), 7);
    const acks = await send(Buffer.concat(feed.map(f => frame(f.message))));
    expect(acks).toHaveLength(feed.length);
    expect(acks.filter(a => /MSA\|AE/.test(a)).length).toBeGreaterThanOrEqual(3);
    expect(acks.filter(a => /MSA\|AR/.test(a)).length).toBe(2);
    const rep = await (await fetch(`${base}/api/feed-report`)).json();
    expect(rep.totals.error).toBe(5); expect(rep.totals.duplicate).toBe(1);
    expect(rep.totals.all).toBeGreaterThan(feed.length);
    expect(rep.timing.avg_delay_s).toBeGreaterThan(0);
    expect(rep.topErrors.length).toBeGreaterThan(0);
    expect(rep.hourly.length).toBeGreaterThan(0);
  });
});