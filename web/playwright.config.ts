import { defineConfig, devices } from "@playwright/test";

// End-to-end test of the built web chat against the offline demo API
// (reglens.api.offline: FakeClient, in-memory search, real ACLs and SQL validator).
// No Postgres, no model, no API key: runs in CI.
const PORT = 8081;

export default defineConfig({
  testDir: "e2e",
  timeout: 30_000,
  retries: process.env.CI ? 1 : 0,
  reporter: process.env.CI ? "github" : "list",
  use: { baseURL: `http://127.0.0.1:${PORT}`, trace: "retain-on-failure" },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
  webServer: {
    command: `pnpm build && cd .. && uv run python -m reglens.api.offline --port ${PORT} --web-dist web/dist`,
    url: `http://127.0.0.1:${PORT}/health`,
    reuseExistingServer: !process.env.CI,
    timeout: 120_000,
  },
});
