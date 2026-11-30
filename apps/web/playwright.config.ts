import { defineConfig } from "@playwright/test";

const externalURL = process.env.E2E_BASE_URL;
const baseURL = externalURL ?? "http://127.0.0.1:18080";

export default defineConfig({
  testDir: "./tests",
  use: { baseURL, channel: process.env.E2E_BROWSER_CHANNEL, viewport: { width: 1366, height: 768 } },
  webServer: externalURL ? undefined : {
    command: "uv run --project apps/api --frozen uvicorn apps.api.app.main:app --port 18080",
    cwd: "../..",
    url: "http://127.0.0.1:18080/healthz",
    timeout: 30000,
  },
});
