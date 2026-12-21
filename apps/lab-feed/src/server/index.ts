import { start } from "./start.js";

const running = await start();
for (const sig of ["SIGTERM", "SIGINT"] as const) process.on(sig, () => void running.close().then(() => process.exit(0)));
