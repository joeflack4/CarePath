import { afterEach, describe, expect, it } from "vitest";
import net from "node:net";
import { MAX_MESSAGES, openDb, prune } from "../src/server/db";
import { MAX_MESSAGE_BYTES, SB, startMllp } from "../src/server/mllp";
import { processMessage } from "../src/server/ingest";
import { sampleSender } from "../src/server/samples";
import { start, type Running } from "../src/server/start";
import { PATIENTS, buildOru, generateSamples } from "../src/server/synthetic";

const running: Running[] = [];
afterEach(async () => { for (const r of running.splice(0)) await r.close(); });

const count = (db: ReturnType<typeof openDb>, table: string) => (db.prepare(`SELECT COUNT(*) AS n FROM ${table}`).get() as { n: number }).n;

describe("sample messages", () => {
  it("a batch has results, a correction, a duplicate and two rejections, and a second batch works too", () => {
    const db = openDb(":memory:");
    for (const at of [1_000_000, 2_000_000]) {
      const statuses = generateSamples(new Date(at)).map(i => processMessage(db, i.message).status);
      expect(statuses).toEqual(["processed", "processed", "processed", "error", "processed", "duplicate", "error", "processed"]);
    }
    const corrected = db.prepare("SELECT value_num, version FROM results WHERE status = 'C'").all();
    expect(corrected.map(r => ({ ...r }))).toEqual([{ value_num: 4.3, version: 2 }, { value_num: 4.3, version: 2 }]);
  });
  it("the button's request sends them through the listener, ignores any text, and is limited", async () => {
    const r = await start({ PORT: "0", MLLP_PORT: "0", DB_PATH: ":memory:" }, () => {});
    running.push(r);
    const url = `http://127.0.0.1:${r.httpPort}/api/sample-messages`;
    const first = await fetch(url, { method: "POST", body: "MSH|visitor text" });
    expect(first.status).toBe(202);
    const { messages, durationMs } = await first.json() as { messages: number; durationMs: number };
    const second = await fetch(url, { method: "POST" });
    expect(second.status).toBe(429);
    expect(Number(second.headers.get("retry-after"))).toBeGreaterThan(0);
    await new Promise(done => setTimeout(done, durationMs + 300));
    expect(count(r.db, "messages")).toBe(messages);
    expect(count(r.db, "messages WHERE raw LIKE '%visitor%'")).toBe(0);
  }, 10_000);
  it("can be sent again after the pause", async () => {
    const db = openDb(":memory:");
    const mllp = await startMllp(db, 0);
    const send = sampleSender((mllp.address() as net.AddressInfo).port, "127.0.0.1", { delayMs: 1, pauseMs: 100 });
    expect(send()).toHaveProperty("messages");
    expect(send()).toHaveProperty("retryAfterS");
    await new Promise(done => setTimeout(done, 200));
    expect(send()).toHaveProperty("messages");
    await new Promise(done => setTimeout(done, 100));
    mllp.close();
  });
});

describe("limits", () => {
  it("keeps only the newest messages, with nothing left pointing at the old ones", () => {
    const db = openDb(":memory:");
    const value = (n: number, extra = {}) => processMessage(db, buildOru({ patient: PATIENTS[0], panel: "CBC", controlId: `P${n}`, filler: `F${n}`, observedAt: new Date(), values: { "718-7": 13 }, ...extra }));
    for (let n = 1; n <= 6; n++) value(n);
    value(7, { filler: "F1", status: "C" }); // A new message correcting an old order
    prune(db, 3);
    expect([count(db, "messages"), count(db, "orders"), count(db, "results")]).toEqual([3, 2, 2]);
    expect(db.prepare("PRAGMA foreign_key_check").all()).toEqual([]);
    prune(db, MAX_MESSAGES);
    expect(count(db, "messages")).toBe(3);
  });
  it("drops a connection that sends too large a message", async () => {
    const db = openDb(":memory:");
    const mllp = await startMllp(db, 0);
    const socket = net.connect((mllp.address() as net.AddressInfo).port, "127.0.0.1");
    socket.on("error", () => {});
    const closed = new Promise(done => socket.on("close", done));
    socket.write(Buffer.concat([Buffer.from([SB]), Buffer.alloc(MAX_MESSAGE_BYTES + 1, "A")]));
    await closed;
    expect(count(db, "messages")).toBe(0);
    mllp.close();
  });
});
