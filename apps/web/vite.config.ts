/// <reference types="vitest/config" />
import path from "node:path"
import { fileURLToPath } from "node:url"

import react from "@vitejs/plugin-react"
import { tanstackRouter } from "@tanstack/router-plugin/vite"
import tailwindcss from "@tailwindcss/vite"
import { defineConfig } from "vite"

const srcPath = fileURLToPath(new URL("./src", import.meta.url))

export default defineConfig({
  plugins: [
    tanstackRouter({ routeFileIgnorePattern: "\\.test\\.[tj]sx?$" }),
    react(),
    tailwindcss(),
  ],
  resolve: {
    alias: {
      "@": path.resolve(srcPath),
    },
  },
  server: {
    // same-origin auth in dev, as in production where Traefik routes /api/auth to apps/auth
    proxy: { "/api/auth": "http://localhost:3001" },
  },
  test: {
    environment: "jsdom",
    setupFiles: ["src/test/setup.ts"],
  },
})
