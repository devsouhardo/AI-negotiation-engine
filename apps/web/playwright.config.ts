import { defineConfig } from "@playwright/test"

export default defineConfig({
  testDir: "../../e2e/flows",
  testMatch: "smoke.spec.ts",
  use: {
    baseURL: "http://localhost:5173",
  },
})
