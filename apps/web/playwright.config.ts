import { defineConfig } from "@playwright/test";

export default defineConfig({
  testDir: "./tests",
  use: { baseURL: "http://127.0.0.1:18080", viewport: { width: 1366, height: 768 } },
  webServer: {
    command: "uv run --project apps/api --frozen uvicorn apps.api.app.main:app --port 18080",
    cwd: "../..",
    url: "http://127.0.0.1:18080/healthz",
    timeout: 30000,
  },
});
