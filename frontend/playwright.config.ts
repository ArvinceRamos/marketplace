// Browser tests (README, "Browser tests"). They need the local Supabase stack with the demo
// data loaded, and start the API and a production build of the site themselves.
import { defineConfig, devices } from "@playwright/test";
import { DEMO_PASSWORD, SITE_URL, API_URL } from "./e2e/settings";

export default defineConfig({
  testDir: "./e2e",
  // The demo accounts are shared, so tests run one at a time.
  workers: 1,
  fullyParallel: false,
  timeout: 60_000,
  expect: { timeout: 20_000 }, // order pages check for news every 15 seconds
  forbidOnly: Boolean(process.env.CI),
  retries: 0, // a retry would hide a real problem, and the first try used the demo data
  reporter: process.env.CI ? [["list"], ["github"], ["html", { open: "never" }]] : "list",
  use: {
    ...devices["Desktop Chrome"],
    baseURL: SITE_URL,
    locale: "en-PH",
    timezoneId: "Asia/Manila",
    screenshot: "only-on-failure",
    trace: "retain-on-failure",
  },
  // Never reuse a running server: it could be an old build, or point somewhere else.
  webServer: [
    {
      command: "uv run --directory ../backend uvicorn app.main:app --port 8000",
      url: `${API_URL}/api/v1/health/ready`,
      env: { ENVIRONMENT: "test", RATE_LIMITS_ENABLED: "false", CORS_ORIGINS: SITE_URL },
      timeout: 60_000,
    },
    {
      command: "npm run build && npm run start",
      url: `${SITE_URL}/safety`,
      env: { NEXT_PUBLIC_API_BASE_URL: API_URL, NEXT_PUBLIC_DEMO_PASSWORD: DEMO_PASSWORD },
      timeout: 240_000,
    },
  ],
});
