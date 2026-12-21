// Runs both apps in one Node process, to save memory. CarePath's Python side starts this and passes requests to it;
// see features/apps/. On AWS it runs as its own service.
//
// Each app is served at the same path visitors see (/apps/<name>/), so nothing rewrites addresses on the way through.
import express from "express";
import { createApp } from "./growth-chart/dist/server/app.js";
import { mockPatients } from "./growth-chart/dist/server/mock.js";
import { openFeed } from "./lab-feed/dist/server/start.js";

const GROWTH_CHART = "/apps/growth-chart";
const LAB_FEED = "/apps/lab-feed";
const LOOPBACK = ["localhost", "127.0.0.1", "[::1]"];

/**
 * @param {Record<string, string | undefined>} env
 *   APPS_PORT, APPS_HOST  where to listen (default: any free port on 127.0.0.1)
 *   MLLP_PORT             the lab feed's listener, always on 127.0.0.1 (default: any free port)
 *   APP_URL               CarePath's public address, for the sign-in redirect
 *   PORT                  CarePath's own web port. Without APP_URL, the address is http://localhost:PORT
 *   CAREPATH_URL          where "Back to CarePath" goes
 */
export async function startApps(env = process.env, log = console.log) {
  const publicUrl = new URL(env.APP_URL || `http://localhost:${env.PORT || 8080}`).origin;
  const feed = await openFeed(
    { MLLP_PORT: env.MLLP_PORT || "0", SEED_ON_START: "true", DB_PATH: ":memory:" },
    // One line per message is a lot of log, so keep only the rest
    line => { if (!line.includes("[mllp]") || line.includes("internal error")) log(line); },
  );

  const app = express();
  app.disable("x-powered-by");
  const server = await new Promise((resolve, reject) => {
    const s = app.listen(Number(env.APPS_PORT || 0), env.APPS_HOST || "127.0.0.1");
    s.once("listening", () => resolve(s));
    s.once("error", reject);
  });
  server.keepAliveTimeout = 65_000; // Longer than the proxy keeps idle connections, so it never reuses a closed one
  const port = server.address().port;

  app.get("/status", (_req, res) => {
    const totals = Object.fromEntries(feed.db.prepare("SELECT status, COUNT(*) AS n FROM messages GROUP BY status").all().map(r => [r.status, r.n]));
    res.json({
      growthChart: { iss: `${publicUrl}${GROWTH_CHART}/mock/fhir`, patients: mockPatients() },
      labFeed: { processed: totals.processed ?? 0, rejected: totals.error ?? 0, duplicate: totals.duplicate ?? 0 },
    });
  });

  for (const base of [GROWTH_CHART, LAB_FEED]) {
    app.get(`${base}/home`, (_req, res) => res.redirect(env.CAREPATH_URL || "/#apps"));
  }

  // The sign-in cookie belongs to one address, so a launch has to start at the one the redirect comes back to.
  app.get(`${GROWTH_CHART}/launch`, (req, res, next) => {
    const host = (req.get("host") ?? "").toLowerCase();
    if (host === new URL(publicUrl).host) return next();
    const sameMachine = LOOPBACK.some(name => host === `${name}:${new URL(publicUrl).port}`);
    if (env.APP_URL || sameMachine) return res.redirect(publicUrl + req.originalUrl);
    res.status(500).type("text/plain").send("The growth chart can't be launched here: APP_URL must be set to this service's public address.");
  });

  app.use(GROWTH_CHART, createApp({
    appUrl: publicUrl + GROWTH_CHART,
    internalUrl: `http://127.0.0.1:${port}${GROWTH_CHART}`,
    clientId: env.SMART_CLIENT_ID || "growth-chart-demo",
  }));
  app.use(LAB_FEED, feed.app);

  return {
    port,
    mllpPort: feed.mllpPort,
    close: async () => {
      server.closeAllConnections();
      await new Promise(resolve => server.close(resolve));
      await feed.close();
    },
  };
}

if (import.meta.main ?? process.argv[1] === import.meta.filename) {
  const apps = await startApps();
  const stop = () => void apps.close().then(() => process.exit(0));
  process.on("SIGTERM", stop);
  process.on("SIGINT", stop);
  if (process.env.APPS_STOP_WITH_PARENT) process.stdin.resume().on("end", stop); // Even if the parent is killed outright
  console.log(JSON.stringify({ ready: true, port: apps.port, mllpPort: apps.mllpPort })); // Read by features/apps/node.py
}
