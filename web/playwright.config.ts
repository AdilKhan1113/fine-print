import { defineConfig } from "@playwright/test";

// Runs against a freshly started demo: `docker compose up`, or `fineprint serve --demo`.
export default defineConfig({
  testDir: "e2e",
  workers: 1, // the story approves things, so the order matters
  reporter: "list",
  use: { baseURL: process.env.FINEPRINT_URL ?? "http://127.0.0.1:8000", locale: "en-GB", trace: "retain-on-failure" },
});
