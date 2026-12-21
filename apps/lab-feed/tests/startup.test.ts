import { afterEach, describe, expect, it } from "vitest";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { resolveHttpPort, seedOnStart, start, type Running } from "../src/server/start";

const running: Running[] = [];
afterEach(async () => { for (const r of running.splice(0)) await r.close(); });
const boot = async (env: Record<string, string>) => {
  const r = await start({ PORT: "0", MLLP_PORT: "0", ...env }, () => {});
  running.push(r);
  return r;
};
const report = async (r: Running) => (await fetch(`http://127.0.0.1:${r.httpPort}/api/feed-report`)).json();

describe("port choice", () => {
  it("uses PORT first, then HTTP_PORT, then 4000", () => {
    expect(resolveHttpPort({ PORT: "8080", HTTP_PORT: "5000" })).toBe(8080);
    expect(resolveHttpPort({ HTTP_PORT: "5000" })).toBe(5000);
    expect(resolveHttpPort({})).toBe(4000);
    expect(resolveHttpPort({ PORT: "", HTTP_PORT: "5000" })).toBe(5000);
  });
  it("only SEED_ON_START=true (or 1/yes) turns seeding on", () => {
    expect(seedOnStart({})).toBe(false);
    expect(seedOnStart({ SEED_ON_START: "false" })).toBe(false);
    expect(seedOnStart({ SEED_ON_START: "true" })).toBe(true);
  });
});

describe("startup", () => {
  it("without SEED_ON_START the database starts empty", async () => {
    const r = await boot({ DB_PATH: ":memory:" });
    expect((await report(r)).totals.all).toBe(0);
  });
  it("SEED_ON_START sends the feed through MLLP before the web server listens: 57 messages, 5 rejected, 1 duplicate", async () => {
    const r = await boot({ SEED_ON_START: "true" }); // no DB_PATH: defaults to memory
    const rep = await report(r); // first request after startup already sees everything
    expect(rep.totals).toEqual({ all: 57, processed: 51, error: 5, duplicate: 1 });
  });
  it("seeds a new database file, but refuses to touch an existing one", async () => {
    const file = path.join(fs.mkdtempSync(path.join(os.tmpdir(), "labfeed-")), "t.db");
    try {
      const r = await boot({ SEED_ON_START: "true", DB_PATH: file });
      expect((await report(r)).totals).toMatchObject({ all: 57, error: 5, duplicate: 1 });
      await r.close(); running.pop();
      const before = fs.readFileSync(file);
      await expect(boot({ SEED_ON_START: "true", DB_PATH: file })).rejects.toThrow(/already exists/);
      expect(fs.readFileSync(file).equals(before)).toBe(true);
    } finally { fs.rmSync(path.dirname(file), { recursive: true, force: true }); }
  });
  it("keeps MLLP on loopback", async () => {
    const r = await boot({});
    expect((r.mllp.address() as { address: string }).address).toBe("127.0.0.1");
  });
});
