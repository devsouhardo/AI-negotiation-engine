import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import worker, {
  Env,
  ExecutionContext,
  ForwardableEmailMessage,
} from "../src/index.js";
import { sign } from "../src/hmac.js";

function createMockMessage(options: {
  to?: string;
  from?: string;
  raw?: Uint8Array | string;
  rawSize?: number;
}) {
  const content = options.raw
    ? typeof options.raw === "string"
      ? new TextEncoder().encode(options.raw)
      : options.raw
    : new TextEncoder().encode("From: supplier@example.com\r\nSubject: Test\r\n\r\nHello");

  const rawSize = options.rawSize ?? content.byteLength;
  let rejectedReason: string | null = null;

  const message: ForwardableEmailMessage & { rejectedReason: string | null } = {
    to: options.to ?? "in+testkey12@ingest-staging.apron.dev",
    from: options.from ?? "supplier@example.com",
    headers: new Headers(),
    rawSize,
    raw: new ReadableStream<Uint8Array>({
      start(controller) {
        controller.enqueue(content);
        controller.close();
      },
    }),
    setReject(reason: string) {
      rejectedReason = reason;
    },
    async forward(_rcptTo: string, _headers?: Headers) {},
    get rejectedReason() {
      return rejectedReason;
    },
  };

  return message;
}

const mockCtx: ExecutionContext = {
  waitUntil: vi.fn(),
  passThroughOnException: vi.fn(),
};

const defaultEnv: Env = {
  INBOUND_EMAIL_HMAC_SECRET: "test-secret",
  API_BASE_URL: "https://api.apron.dev",
  INGEST_DOMAIN: "ingest-staging.apron.dev",
  RETRY_DELAYS_MS: [0, 0, 0],
};

function toArrayBuffer(text: string): ArrayBuffer {
  const bytes = new TextEncoder().encode(text);
  const copy = new Uint8Array(bytes.byteLength);
  copy.set(bytes);
  return copy.buffer as ArrayBuffer;
}

describe("email handler", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("posts multipart with signature and recipient", async () => {
    const rawContent = "MIME body content for testing signature";
    const msg = createMockMessage({ raw: rawContent });
    const expectedSig = await sign(
      toArrayBuffer(rawContent),
      defaultEnv.INBOUND_EMAIL_HMAC_SECRET
    );

    let recordedUrl = "";
    let recordedHeaders: Record<string, string> = {};
    let recordedBody: FormData | null = null;

    vi.spyOn(globalThis, "fetch").mockImplementation(
      async (input: RequestInfo | URL, init?: RequestInit) => {
        recordedUrl = input.toString();
        recordedHeaders = (init?.headers ?? {}) as Record<string, string>;
        recordedBody = init?.body as FormData;
        return new Response(
          JSON.stringify({ document_id: "doc-123", duplicate: false }),
          { status: 201, headers: { "Content-Type": "application/json" } }
        );
      }
    );

    await worker.email(msg, defaultEnv, mockCtx);

    expect(recordedUrl).toBe("https://api.apron.dev/ingest/email");
    expect(recordedHeaders["X-Ingest-Signature"]).toBe(expectedSig);
    expect(recordedBody).toBeDefined();
    const form = recordedBody as unknown as FormData;
    expect(form.get("recipient")).toBe(msg.to);

    const rawBlob = form.get("raw") as unknown as Blob;
    expect(rawBlob).toBeDefined();
    const rawBytes = new Uint8Array(await rawBlob.arrayBuffer());
    expect(new TextDecoder().decode(rawBytes)).toBe(rawContent);
    expect(msg.rejectedReason).toBeNull();
  });

  it("rejects over 25MB without fetching", async () => {
    const fetchSpy = vi.spyOn(globalThis, "fetch");
    const msg = createMockMessage({
      rawSize: 26 * 1024 * 1024, // 26 MB
    });

    await worker.email(msg, defaultEnv, mockCtx);

    expect(msg.rejectedReason).toBe("Message exceeds 25 MB limit");
    expect(fetchSpy).not.toHaveBeenCalled();
  });

  it("rejects non ingest recipient without fetching", async () => {
    const fetchSpy = vi.spyOn(globalThis, "fetch");
    const msg = createMockMessage({
      to: "hello@ingest.test",
    });

    await worker.email(msg, defaultEnv, mockCtx);

    expect(msg.rejectedReason).toBe("Unknown recipient");
    expect(fetchSpy).not.toHaveBeenCalled();
  });

  it("retries 5xx then succeeds", async () => {
    let callCount = 0;
    vi.spyOn(globalThis, "fetch").mockImplementation(async () => {
      callCount++;
      if (callCount <= 2) {
        return new Response("Service Unavailable", {
          status: 503,
          statusText: "Service Unavailable",
        });
      }
      return new Response(
        JSON.stringify({ document_id: "doc-123", duplicate: false }),
        { status: 201, headers: { "Content-Type": "application/json" } }
      );
    });

    const msg = createMockMessage({});
    await expect(worker.email(msg, defaultEnv, mockCtx)).resolves.toBeUndefined();

    expect(callCount).toBe(3);
    expect(msg.rejectedReason).toBeNull();
  });

  it("throws after 4 failed attempts", async () => {
    let callCount = 0;
    vi.spyOn(globalThis, "fetch").mockImplementation(async () => {
      callCount++;
      return new Response("Internal Server Error", {
        status: 500,
        statusText: "Internal Server Error",
      });
    });

    const msg = createMockMessage({});
    await expect(worker.email(msg, defaultEnv, mockCtx)).rejects.toThrow(
      /ingest_email failed after 4 attempts/
    );

    expect(callCount).toBe(4);
  });

  it("4xx rejects and does not retry", async () => {
    let callCount = 0;
    vi.spyOn(globalThis, "fetch").mockImplementation(async () => {
      callCount++;
      return new Response(
        JSON.stringify({
          title: "Unknown ingest key",
          type: "unknown_ingest_key",
          status: 404,
        }),
        { status: 404, headers: { "Content-Type": "application/json" } }
      );
    });

    const msg = createMockMessage({});
    await worker.email(msg, defaultEnv, mockCtx);

    expect(callCount).toBe(1);
    expect(msg.rejectedReason).toBe("Unknown ingest key");
  });

  it("429 then 201 retries, delivers once and never rejects", async () => {
    let callCount = 0;
    vi.spyOn(globalThis, "fetch").mockImplementation(async () => {
      callCount++;
      if (callCount === 1) {
        return new Response(
          JSON.stringify({ title: "Too many requests", status: 429 }),
          { status: 429, headers: { "Retry-After": "0" } }
        );
      }
      return new Response(
        JSON.stringify({ document_id: "doc-123", duplicate: false }),
        { status: 201, headers: { "Content-Type": "application/json" } }
      );
    });

    const msg = createMockMessage({});
    await expect(worker.email(msg, defaultEnv, mockCtx)).resolves.toBeUndefined();

    expect(callCount).toBe(2);
    expect(msg.rejectedReason).toBeNull();
  });

  it("408 is retried, not rejected", async () => {
    let callCount = 0;
    vi.spyOn(globalThis, "fetch").mockImplementation(async () => {
      callCount++;
      return callCount === 1
        ? new Response("timeout", { status: 408 })
        : new Response("{}", { status: 201 });
    });

    const msg = createMockMessage({});
    await worker.email(msg, defaultEnv, mockCtx);

    expect(callCount).toBe(2);
    expect(msg.rejectedReason).toBeNull();
  });

  it("honours Retry-After seconds over the backoff delay", async () => {
    vi.useFakeTimers();
    try {
      let callCount = 0;
      let firstPost!: () => void;
      const posted = new Promise<void>((resolve) => (firstPost = resolve));
      vi.spyOn(globalThis, "fetch").mockImplementation(async () => {
        callCount++;
        firstPost();
        return callCount === 1
          ? new Response("slow down", { status: 429, headers: { "Retry-After": "7" } })
          : new Response("{}", { status: 201 });
      });

      const msg = createMockMessage({});
      const done = worker.email(msg, defaultEnv, mockCtx);
      // Reading and signing the body takes real event-loop turns, so the clock
      // starts only once the first POST is out and the retry timer can exist.
      await posted;
      await vi.advanceTimersByTimeAsync(6999);
      expect(callCount).toBe(1);
      await vi.advanceTimersByTimeAsync(1);
      await done;

      expect(callCount).toBe(2);
      expect(msg.rejectedReason).toBeNull();
    } finally {
      vi.useRealTimers();
    }
  });

  it("duplicate 200 treated as success", async () => {
    let callCount = 0;
    vi.spyOn(globalThis, "fetch").mockImplementation(async () => {
      callCount++;
      return new Response(
        JSON.stringify({ document_id: "doc-123", duplicate: true }),
        { status: 200, headers: { "Content-Type": "application/json" } }
      );
    });

    const msg = createMockMessage({});
    await expect(worker.email(msg, defaultEnv, mockCtx)).resolves.toBeUndefined();

    expect(callCount).toBe(1);
    expect(msg.rejectedReason).toBeNull();
  });
});
