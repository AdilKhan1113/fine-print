import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

const api = process.env.FINEPRINT_API ?? "http://127.0.0.1:8000";

export default defineConfig({
  plugins: [react()],
  server: { host: "127.0.0.1", port: 5173, proxy: { "/api": api } },
  build: { target: "es2023" },
  test: { environment: "jsdom", include: ["src/**/*.test.{ts,tsx}"], setupFiles: "src/test-setup.ts" },
});
