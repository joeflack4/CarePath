// Both apps in one process, under their sub-paths. Needs `npm run build` first.
import { afterEach, describe, expect, it } from "vitest";
import { startApps } from "../server.mjs";

const running = [];
afterEach(async () => { for (const apps of running.splice(0)) await apps.close(); });

async function boot(env = {}) {
  const apps = await startApps({ PORT: "8120", ...env }, () => {});
  running.push(apps);
  const local = `http://127.0.0.1:${apps.port}`;
  // fetch() can't set Host, and the public address isn't real here
  const get = (path, { cookie = "", host = "localhost:8120", method = "GET" } = {}) => new Promise((resolve, reject) => {
    import("node:http").then(({ request }) => request(local + path, { method, headers: { cookie, host } }, res => {
      let body = "";
      res.on("data", d => { body += d; }).on("end", () => resolve({ status: res.statusCode, headers: res.headers, body }));
    }).on("error", reject).end());
  });
  return { ...apps, get };
}

// Follows redirects like a browser, all of which must stay on the public address
async function launch(app, path, publicUrl = "http://localhost:8120") {
  let cookie = "", setCookie = "";
  for (let i = 0; i < 6; i++) {
    const res = await app.get(path, { cookie, host: new URL(publicUrl).host });
    if (res.headers["set-cookie"]) { setCookie = res.headers["set-cookie"][0]; cookie = setCookie.split(";")[0]; }
    if (!res.headers.location) return { cookie, setCookie, path };
    const next = new URL(res.headers.location, publicUrl);
    expect(next.origin).toBe(publicUrl);
    path = next.pathname + next.search;
  }
  throw new Error("too many redirects");
}

describe("growth chart under /apps/growth-chart", () => {
  it("completes an EHR launch with the address and patients from /status", async () => {
    const app = await boot({ APP_URL: "https://carepath.example.test" });
    const { growthChart } = JSON.parse((await app.get("/status")).body);
    expect(growthChart.iss).toBe("https://carepath.example.test/apps/growth-chart/mock/fhir");
    for (const patient of growthChart.patients) {
      const query = new URLSearchParams({ iss: growthChart.iss, launch: patient.id });
      const { cookie, setCookie, path } = await launch(app, `/apps/growth-chart/launch?${query}`, "https://carepath.example.test");
      expect(path).toBe("/apps/growth-chart/");
      expect(setCookie).toMatch(/HttpOnly; SameSite=Lax; Path=\/apps\/growth-chart\/; .*Secure/);
      const growth = JSON.parse((await app.get("/apps/growth-chart/api/growth", { cookie })).body);
      expect(growth.patient.name).toBe(patient.name);
    }
  });
  it("returns errors to its own page, as a code only", async () => {
    const app = await boot();
    expect((await launch(app, "/apps/growth-chart/launch?iss=mock&launch=denied")).path).toBe("/apps/growth-chart/?error=access_denied");
  });
  it("prefers its own cookie to a same-named one from another path", async () => {
    const app = await boot();
    const { cookie } = await launch(app, "/apps/growth-chart/launch?iss=mock&launch=demo-boy");
    const session = await app.get("/apps/growth-chart/api/session", { cookie: `${cookie}; growth_app_session=someone-elses` });
    expect(JSON.parse(session.body).authenticated).toBe(true);
  });
  it("moves a launch from another address to the public one, and refuses if that isn't known", async () => {
    const path = "/apps/growth-chart/launch?iss=mock";
    const local = await boot();
    expect((await local.get(path, { host: "127.0.0.1:8120" })).headers.location).toBe(`http://localhost:8120${path}`);
    expect((await local.get(path, { host: "elsewhere.example.test" })).status).toBe(500);
    const deployed = await boot({ APP_URL: "https://carepath.example.test" });
    expect((await deployed.get(path, { host: "other.example.test" })).headers.location).toBe(`https://carepath.example.test${path}`);
  });
});

describe("lab feed under /apps/lab-feed", () => {
  it("has the synthetic feed when it starts, and full FHIR addresses", async () => {
    const app = await boot();
    expect(JSON.parse((await app.get("/status")).body).labFeed).toEqual({ processed: 51, rejected: 5, duplicate: 1 });
    const bundle = JSON.parse((await app.get("/apps/lab-feed/fhir/Observation?patient=1")).body);
    expect(bundle.entry[0].fullUrl).toMatch(/^http:\/\/localhost:8120\/apps\/lab-feed\/fhir\/Observation\/\d+$/);
  });
  it("offers the sample button", async () => {
    const app = await boot();
    expect((await app.get("/apps/lab-feed/api/sample-messages", { method: "POST" })).status).toBe(202);
  });
});

it("both apps link back to CarePath", async () => {
  const local = await boot();
  const aws = await boot({ CAREPATH_URL: "https://frontend.example.test/#apps" });
  for (const name of ["growth-chart", "lab-feed"]) {
    expect((await local.get(`/apps/${name}/home`)).headers.location).toBe("/#apps");
    expect((await aws.get(`/apps/${name}/home`)).headers.location).toBe("https://frontend.example.test/#apps");
  }
});
