/// <reference types="node" />
import crypto from "node:crypto";
import { describe, expect, it } from "vitest";
import { sign } from "../src/hmac.js";

function toArrayBuffer(text: string): ArrayBuffer {
  const bytes = new TextEncoder().encode(text);
  const copy = new Uint8Array(bytes.byteLength);
  copy.set(bytes);
  return copy.buffer as ArrayBuffer;
}

describe("hmac", () => {
  it("signs known vector", async () => {
    const body = toArrayBuffer("abc");
    const secret = "secret";
    const expectedHex = crypto
      .createHmac("sha256", secret)
      .update("abc")
      .digest("hex");
    const sig = await sign(body, secret);
    expect(sig).toBe(`sha256=${expectedHex}`);
  });

  it("different body different signature", async () => {
    const body1 = toArrayBuffer("message one");
    const body2 = toArrayBuffer("message two");
    const secret = "shared-secret";
    const sig1 = await sign(body1, secret);
    const sig2 = await sign(body2, secret);
    expect(sig1).not.toBe(sig2);
  });
});
