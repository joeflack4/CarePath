import { createApp } from "./app.js";

const port = Number(process.env.PORT || 3000);
// Behind an HTTPS proxy (Cloud Run) set APP_URL to the public https:// address: it controls the sign-in
// redirect, the Secure cookie flag and the mock server's addresses.
const app = createApp({
  appUrl: process.env.APP_URL || `http://localhost:${port}`,
  clientId: process.env.SMART_CLIENT_ID || "growth-chart-demo",
  internalUrl: `http://127.0.0.1:${port}`,
});
// HOST=0.0.0.0 in the container; unset locally (all interfaces).
const host = process.env.HOST;
const started = () => console.log(`SMART growth chart listening on ${host || "all interfaces"}:${port}`);
if (host) app.listen(port, host, started); else app.listen(port, started);
