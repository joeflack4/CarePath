import { afterAll, beforeAll, describe, expect, it } from "vitest";
import type { Server } from "node:http";
import type { AddressInfo } from "node:net";
import { openDb } from "../src/server/db";
import { createApi } from "../src/server/api";

let http: Server, base = "";
beforeAll(async () => {
  http = createApi(openDb(":memory:")).listen(0);
  await new Promise(r => http.once("listening", r));
  base = `http://127.0.0.1:${(http.address() as AddressInfo).port}`;
});
afterAll(() => { http.close(); });

describe("headers and errors", () => {
  it("sets security headers and hides X-Powered-By on pages, API, FHIR and errors", async () => {
    for (const path of ["/", "/api/health", "/api/patients", "/fhir/Observation", "/robots.txt", "/nope"]) {
      const r = await fetch(base + path);
      expect(r.headers.get("x-powered-by"), path).toBeNull();
      expect(r.headers.get("x-content-type-options"), path).toBe("nosniff");
      expect(r.headers.get("referrer-policy"), path).toBe("no-referrer");
      expect(r.headers.get("x-frame-options"), path).toBe("DENY");
      const csp = r.headers.get("content-security-policy")!;
      expect(csp, path).toContain("default-src 'self'"); expect(csp).toContain("frame-ancestors 'none'"); expect(csp).not.toContain("unsafe-");
    }
  });
  it("serves robots.txt that disallows everything, and a light health check", async () => {
    expect(await (await fetch(base + "/robots.txt")).text()).toBe("User-agent: *\nDisallow: /\n");
    expect(await (await fetch(base + "/api/health")).json()).toEqual({ ok: true });
  });
  it("adds Strict-Transport-Security only when the proxy says HTTPS", async () => {
    expect((await fetch(base + "/api/health", { headers: { "x-forwarded-proto": "https" } })).headers.get("strict-transport-security")).toContain("max-age=");
    expect((await fetch(base + "/api/health")).headers.get("strict-transport-security")).toBeNull();
  });
  it("is read-only and answers errors with short fixed messages", async () => {
    const post = await fetch(base + "/api/patients", { method: "POST", body: "x".repeat(100_000) });
    expect(post.status).toBe(405);
    for (const r of [post, await fetch(base + "/nope"), await fetch(base + "/api/results")]) {
      const text = await r.text();
      expect(text).not.toMatch(/\bat \S+ \(|node_modules|\.ts:|[A-Z]:\\|\/src\//);
      expect(text.length).toBeLessThan(80);
    }
  });
});
