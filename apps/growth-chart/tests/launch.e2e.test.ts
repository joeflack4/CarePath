import { afterAll, beforeAll, describe, expect, it, vi } from "vitest";
import type { Server } from "node:http";
import { createApp } from "../src/server/app";

const port = 30000 + Math.floor(Math.random() * 20000);
const base = `http://localhost:${port}`;
let server: Server;
beforeAll(async () => {
  server = createApp({ appUrl: base, clientId: "test" }).listen(port);
  await new Promise(r => server.once("listening", r));
});
afterAll(() => { server.close(); });

// Follow the redirect chain by hand, carrying the session cookie like a browser.
async function launch(query: string) {
  let url = `${base}/launch?${query}`, cookie = "";
  for (let i = 0; i < 10; i++) {
    const res = await fetch(url, { redirect: "manual", headers: { cookie } });
    const set = res.headers.get("set-cookie"); if (set) cookie = set.split(";")[0];
    const loc = res.headers.get("location");
    if (!loc) return { cookie, url, res };
    url = new URL(loc, base).toString();
    if (url.startsWith(base + "/?")) return { cookie, url, res };
  }
  throw new Error("too many redirects");
}

describe("SMART launch flow (mock server)", () => {
  it("EHR launch ends authenticated, with tokens kept server-side", async () => {
    const { cookie, url } = await launch("iss=mock&launch=demo-girl");
    expect(new URL(url).search).toBe("");
    expect(cookie).toMatch(/^growth_app_session=/);
    const session = await (await fetch(`${base}/api/session`, { headers: { cookie } })).json();
    expect(session.authenticated).toBe(true);
    const r = await fetch(`${base}/api/growth`, { headers: { cookie } });
    const g = await r.json();
    expect(g.patient.name).toBe("Avery Example");
    expect(g.series.height.length).toBeGreaterThan(10);
    expect(g.fetched).toBeGreaterThan(12); // more than one page was followed
    expect(g.skipped.length).toBe(3);
    expect(JSON.stringify(g)).not.toMatch(/access_token|accessToken/);
    for (const p of g.series.height) if (p.percentile != null) expect(p.percentile).toBeGreaterThan(0.5);
  });
  it("standalone launch works too", async () => {
    const { cookie } = await launch("iss=mock");
    const g = await (await fetch(`${base}/api/growth`, { headers: { cookie } })).json();
    expect(g.patient.id).toBe("demo-girl");
  });
  it("reports denied access", async () => {
    const { url } = await launch("iss=mock&launch=denied");
    expect(new URL(url).searchParams.get("error")).toBe("access_denied");
  });
  it("reports a missing scope", async () => {
    const { url } = await launch("iss=mock&launch=noscope");
    expect(new URL(url).searchParams.get("error")).toBe("missing_scope");
  });
  it("handles an expired token", async () => {
    const { cookie } = await launch("iss=mock&launch=expired");
    await new Promise(r => setTimeout(r, 1200));
    const r = await fetch(`${base}/api/growth`, { headers: { cookie } });
    expect(r.status).toBe(401);
    expect((await r.json()).error).toBe("session_expired");
  });
  it("rejects missing or unlisted iss, and unauthenticated data requests", async () => {
    expect((await launch("")).url).toContain("error=missing_iss");
    expect((await launch("iss=https://evil.example/fhir")).url).toContain("error=iss_not_allowed");
    expect((await fetch(`${base}/api/growth`)).status).toBe(401);
  });
  it("rejects a callback with a wrong state", async () => {
    const { cookie } = await launch("iss=mock&launch=demo-girl");
    const res = await fetch(`${base}/callback?code=x&state=bad`, { redirect: "manual", headers: { cookie } });
    expect(res.headers.get("location")).toContain("error=");
  });
});

describe("public SMART sandbox quirks (discovery stubbed, no network)", () => {
  it("adds the sandbox's empty launch option to a standalone launch, but never for an EHR launch's own value", async () => {
    const realFetch = globalThis.fetch;
    vi.stubGlobal("fetch", (u: any, init?: any) => String(u).startsWith("https://launch.smarthealthit.org/")
      ? Promise.resolve(new Response(JSON.stringify({ authorization_endpoint: "https://launch.smarthealthit.org/v/r4/auth/authorize", token_endpoint: "https://launch.smarthealthit.org/v/r4/auth/token" }), { headers: { "content-type": "application/json" } }))
      : realFetch(u, init));
    try {
      const iss = encodeURIComponent("https://launch.smarthealthit.org/v/r4/fhir");
      const standalone = await fetch(`${base}/launch?iss=${iss}`, { redirect: "manual" });
      const u1 = new URL(standalone.headers.get("location")!);
      expect(u1.searchParams.get("launch")).toBe("e30");
      expect(u1.searchParams.get("scope")).toContain("launch/patient");
      const ehr = await fetch(`${base}/launch?iss=${iss}&launch=abc123`, { redirect: "manual" });
      const u2 = new URL(ehr.headers.get("location")!);
      expect(u2.searchParams.get("launch")).toBe("abc123");
      expect(u2.searchParams.get("scope")).toMatch(/(^| )launch( |$)/);
    } finally { vi.unstubAllGlobals(); }
  });
});
