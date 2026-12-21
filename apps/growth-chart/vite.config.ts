import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// The Node server owns /api, /launch, /callback and /mock; Vite proxies them in dev.
const server = "http://localhost:3000";
export default defineConfig({
  root: "src/web",
  base: "./", // Relative addresses, so the app also works under a sub-path
  plugins: [react()],
  test: { root: '.', include: ['tests/**/*.test.ts'] },
  build: { outDir: "../../dist/web", emptyOutDir: true },
  server: { port: 5173, proxy: { "/api": server, "/launch": server, "/callback": server, "/mock": server } },
});

