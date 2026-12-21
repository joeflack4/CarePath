import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

const api = "http://localhost:4000";
export default defineConfig({
  root: "src/web",
  plugins: [react()],
  test: { root: ".", include: ["tests/**/*.test.ts"] },
  build: { outDir: "../../dist/web", emptyOutDir: true },
  server: { port: 5174, proxy: { "/api": api, "/fhir": api } },
});