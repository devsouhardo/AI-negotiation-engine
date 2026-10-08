import "@testing-library/jest-dom/vitest";
import { cleanup } from "@testing-library/react";
import { afterEach } from "vitest";

// Vitest runs without `globals`, so Testing Library does not register its own
// auto-cleanup. Without this every render in a file stacks up in the same
// document and the second one fails with "found multiple elements".
afterEach(cleanup);

// Node 25+ ships its own global `localStorage`, which is undefined without
// --localstorage-file and shadows jsdom's. Point it back at jsdom's.
declare const jsdom: { window: Window };
if (typeof jsdom !== "undefined" && !(globalThis.localStorage as Storage | undefined)) {
  Object.defineProperty(globalThis, "localStorage", { value: jsdom.window.localStorage, configurable: true });
}
