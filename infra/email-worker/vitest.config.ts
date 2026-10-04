import { defineConfig } from "vitest/config";

// Tests drive the handler with mocked email messages and fetch, so plain Node is
// enough; the workers pool pulled in a Miniflare with vulnerable undici and sharp.
export default defineConfig({});
