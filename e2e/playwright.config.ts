import { defineConfig, devices } from "@playwright/test";
import { env } from "./helpers/env";

// The suite never boots the app. It runs against an already-running stack: local (make dev + make seed),
// staging, or an isolated cloud box. Video and trace are the proof and are gitignored output.
export default defineConfig({
  testDir: ".",
  testMatch: ["specs/**/*.spec.ts", "flows/**/*.spec.ts"],
  globalSetup: "./helpers/global-setup.ts",
  fullyParallel: false,
  workers: 1,
  retries: process.env.CI ? 1 : 0,
  timeout: 60_000,
  expect: { timeout: 10_000 },
  // results.json feeds CI's fixme-count gate (.github/workflows/ci.yml, issue 479).
  reporter: [
    ["list"],
    ["html", { open: "never", outputFolder: "playwright-report" }],
    ["json", { outputFile: "test-results/results.json" }],
  ],
  outputDir: "test-results",
  use: {
    baseURL: env.webUrl,
    trace: "retain-on-failure",
    video: "retain-on-failure",
    screenshot: "only-on-failure",
    actionTimeout: 15_000,
    navigationTimeout: 30_000,
  },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"], colorScheme: "dark" } }],
});
