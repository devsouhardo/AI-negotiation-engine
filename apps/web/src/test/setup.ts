import "@testing-library/jest-dom/vitest";
import { cleanup } from "@testing-library/react";
import { afterEach } from "vitest";

// Vitest runs without `globals`, so Testing Library does not register its own
// auto-cleanup. Without this every render in a file stacks up in the same
// document and the second one fails with "found multiple elements".
afterEach(cleanup);
