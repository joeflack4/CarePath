import { afterEach, describe, expect, it } from "vitest";
import type { Server } from "node:http";
import { createApp, type AppOptions } from "../src/server/app";
import { ExpiringMap } from "../src/server/expiring";

const servers: Server[] = [];
afterEach(() => { for (const s of servers.splice(0)) s.close(); });

// Starts the app on a local port. `appUrl` is the address the app believes it has (it may be an https://
// address that only a proxy would serve); `local` is where requests really go.
async function boot(o: Partial<AppOptions> = {}) {
  const port = 30000 + Math.floor(Math.random() * 20000);
  const local = `http://localhost:${port}`;
  const server = createApp({ clientId: "t", internalUrl: local, ...o, appUrl: o.appUrl ?? local }).listen(port);
  const appUrl = (o.appUrl ?? local).replace(/\/+$/, "");
  servers.push(server);
  await new Promise(r => server.once("listening", r));
  return { local, appUrl, get: (path: string, cookie = "") => fetch(local + path, { headers: { cookie }, redirect: "manual" }) };
}

// Follow the redirect chain by hand like a browser, mapping the public address onto the local server.
async function launch(app: { local: string; appUrl: string }, query: string) {
  let url = `${app.appUrl}/launch?${query}`, cookie = "", setCookie = "";
  for (let i = 0; i < 10; i++) {
    const res = await fetch(url.replace(app.appUrl, app.local), { redirect: "manual", headers: { cookie } });
    const set = res.headers.get("set-cookie"); if (set) { setCookie = set; cookie = set.split(";")[0]; }
    const loc = res.headers.get("location");
    if (!loc) return { cookie, setCookie, url };
    url = new URL(loc, app.appUrl).toString();
    if (url.startsWith(app.appUrl + "/?")) return { cookie, setCookie, url };
  }
  throw new Error("too many redirects");
}
const authenticated = async (app: { local: string }, cookie: string) =>
  (await (await fetch(`${app.local}/api/session`, { headers: { cookie } })).json()).authenticated as boolean;

describe("ExpiringMap", () => {
  it("expires entries after the time limit", () => {
    let t = 0; const m = new ExpiringMap<number>(1000, 10, () => t);
    m.set("a", 1); t = 999; expect(m.get("a")).toBe(1);
    t = 1000; expect(m.get("a")).toBeUndefined(); expect(m.size).toBe(0);
  });
  it("drops the oldest entries when the cap is reached", () => {
    let t = 0; const m = new ExpiringMap<number>(1000, 3, () => t);
    for (const k of ["a", "b", "c", "d"]) { m.set(k, 1); t += 1; }
    expect(m.size).toBe(3);
    expect(m.get("a")).toBeUndefined();
    expect(["b", "c", "d"].map(k => m.get(k))).toEqual([1, 1, 1]);
  });
});

describe("sessions", () => {
  it("are capped: the oldest is dropped first", async () => {
    const app = await boot({ maxSessions: 2 });
    const a = await launch(app, "iss=mock&launch=demo-girl");
    const b = await launch(app, "iss=mock&launch=demo-boy");
    expect(await authenticated(app, a.cookie)).toBe(true);
    const c = await launch(app, "iss=mock&launch=demo-girl");
    expect(await authenticated(app, a.cookie)).toBe(false);
    expect(await authenticated(app, b.cookie)).toBe(true);
    expect(await authenticated(app, c.cookie)).toBe(true);
  });
  it("expire after the time limit, and the cookie says so", async () => {
    const app = await boot({ sessionTtlMs: 700 });
    const { cookie, setCookie } = await launch(app, "iss=mock&launch=demo-girl");
    expect(setCookie).toContain("Max-Age=1");
    expect(await authenticated(app, cookie)).toBe(true);
    await new Promise(r => setTimeout(r, 900));
    expect(await authenticated(app, cookie)).toBe(false);
    expect((await app.get("/api/growth", cookie)).status).toBe(401);
  });
});

describe("behind an HTTPS proxy (APP_URL=https://...)", () => {
  it("uses APP_URL for the redirect, the mock server's addresses and a Secure cookie, and still completes the launch", async () => {
    const app = await boot({ appUrl: "https://demo.example.test/" }); // trailing slash is tolerated
    const first = await app.get("/launch?iss=https://demo.example.test/mock/fhir&launch=demo-girl");
    expect(first.status).toBe(302);
    const auth = new URL(first.headers.get("location")!);
    expect(auth.origin).toBe("https://demo.example.test");
    expect(auth.pathname).toBe("/mock/auth/authorize");
    expect(auth.searchParams.get("redirect_uri")).toBe("https://demo.example.test/callback");
    expect(auth.searchParams.get("aud")).toBe("https://demo.example.test/mock/fhir");
    const { cookie, setCookie, url } = await launch(app, "iss=mock&launch=demo-girl");
    expect(setCookie).toMatch(/HttpOnly/); expect(setCookie).toMatch(/Secure/); expect(setCookie).toMatch(/SameSite=Lax/);
    expect(url).toBe("https://demo.example.test/");
    const g = await (await app.get("/api/growth", cookie)).json();
    expect(g.patient.name).toBe("Avery Example");
  });
  it("sets no Secure flag for a plain http APP_URL", async () => {
    const app = await boot();
    expect((await launch(app, "iss=mock&launch=demo-girl")).setCookie).not.toMatch(/Secure/);
  });
  it("the mock authorize endpoint only redirects to this app's own callback", async () => {
    const app = await boot({ appUrl: "https://demo.example.test" });
    const q = "response_type=code&state=s&code_challenge=abc&code_challenge_method=S256";
    expect((await app.get(`/mock/auth/authorize?${q}&redirect_uri=https://evil.example/cb`)).status).toBe(400);
    expect((await app.get(`/mock/auth/authorize?${q}&redirect_uri=https://demo.example.test/callback`)).status).toBe(302);
  });
});

describe("headers and errors", () => {
  it("sets security headers, hides X-Powered-By, and serves robots.txt and /api/health", async () => {
    const app = await boot();
    for (const path of ["/", "/api/health", "/robots.txt", "/nope"]) {
      const r = await app.get(path);
      expect(r.headers.get("x-powered-by"), path).toBeNull();
      expect(r.headers.get("x-content-type-options"), path).toBe("nosniff");
      expect(r.headers.get("referrer-policy"), path).toBe("no-referrer");
      expect(r.headers.get("x-frame-options"), path).toBe("DENY");
      const csp = r.headers.get("content-security-policy")!;
      expect(csp, path).toContain("default-src 'self'"); expect(csp).toContain("frame-ancestors 'none'"); expect(csp).not.toContain("unsafe-");
    }
    expect(await (await app.get("/api/health")).json()).toEqual({ ok: true });
    const robots = await app.get("/robots.txt");
    expect(await robots.text()).toBe("User-agent: *\nDisallow: /\n");
  });
  it("adds Strict-Transport-Security when the proxy says the request was HTTPS", async () => {
    const app = await boot();
    const r = await fetch(app.local + "/api/health", { headers: { "x-forwarded-proto": "https" } });
    expect(r.headers.get("strict-transport-security")).toContain("max-age=");
    expect((await app.get("/api/health")).headers.get("strict-transport-security")).toBeNull();
  });
  it("gives short fixed errors without stack traces or paths", async () => {
    const app = await boot();
    const bad = await fetch(app.local + "/mock/auth/token", { method: "POST", headers: { "content-type": "application/json" }, body: "{not json" });
    expect(bad.status).toBe(400);
    const big = await fetch(app.local + "/mock/auth/token", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ x: "a".repeat(50_000) }) });
    expect(big.status).toBe(413);
    for (const r of [bad, big, await app.get("/nope")]) {
      const text = await r.text();
      expect(text).not.toMatch(/\bat \S+ \(|node_modules|\.ts:|[A-Z]:\\|\/src\//);
      expect(text.length).toBeLessThan(80);
    }
  });
});
