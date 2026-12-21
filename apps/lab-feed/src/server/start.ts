import fs from "node:fs";
import type { Server } from "node:http";
import type net from "node:net";
import type { DatabaseSync } from "node:sqlite";
import { openDb } from "./db.js";
import { createApi } from "./api.js";
import { startMllp } from "./mllp.js";
import { seedThroughMllp } from "./seed.js";

type Env = Record<string, string | undefined>;
const num = (v: string | undefined) => (v === undefined || v.trim() === "" ? undefined : Number(v));

/** PORT (set by Cloud Run and most hosts) first, then HTTP_PORT, then 4000. */
export function resolveHttpPort(env: Env): number {
  return num(env.PORT) ?? num(env.HTTP_PORT) ?? 4000;
}
export const seedOnStart = (env: Env) => ["true", "1", "yes"].includes((env.SEED_ON_START ?? "").trim().toLowerCase());

export interface Running { db: DatabaseSync; http: Server; mllp: net.Server; httpPort: number; mllpPort: number; close(): Promise<void> }

export async function start(env: Env = process.env, log: (s: string) => void = console.log): Promise<Running> {
  const seed = seedOnStart(env);
  // A demo that reloads its data on every start should not keep a database: default to memory.
  const dbPath = env.DB_PATH || (seed ? ":memory:" : "./data/labfeed.db");
  // Seeding needs an empty database. Never delete someone's file to get one: stop and say so instead.
  if (seed && dbPath !== ":memory:" && fs.existsSync(dbPath)) {
    throw new Error(`SEED_ON_START needs an empty database, but ${dbPath} already exists. Use DB_PATH=:memory:, choose a new file, or delete it yourself.`);
  }
  const db = openDb(dbPath);

  // The MLLP listener binds to loopback by default: it must not be exposed publicly.
  const mllp = await startMllp(db, num(env.MLLP_PORT) ?? 2575, env.MLLP_HOST || "127.0.0.1", s => log(`${new Date().toISOString()} [mllp] ${s}`));
  const mllpPort = (mllp.address() as net.AddressInfo).port;

  if (seed) {
    // Through the real listener, and finished before the web server accepts its first request.
    const acks = await seedThroughMllp(mllpPort, env.MLLP_HOST && env.MLLP_HOST !== "0.0.0.0" ? env.MLLP_HOST : "127.0.0.1");
    log(`Seeded the synthetic feed through MLLP: ${JSON.stringify(acks)}`);
  }

  const httpPort = resolveHttpPort(env);
  const app = createApi(db);
  const http = await new Promise<Server>((resolve, reject) => {
    const s: Server = env.HOST ? app.listen(httpPort, env.HOST) : app.listen(httpPort);
    s.once("listening", () => resolve(s)); s.once("error", reject);
  });
  const actual = (http.address() as net.AddressInfo).port;
  log(`Dashboard + FHIR API on port ${actual}, MLLP on port ${mllpPort}`);
  return {
    db, http, mllp, httpPort: actual, mllpPort,
    close: async () => { http.closeAllConnections(); await new Promise(r => http.close(r)); await new Promise(r => mllp.close(r)); db.close(); },
  };
}
