import { sign } from "./hmac.js";
import { monitor, type MonitorEnv } from "./monitor.js";

export interface Env extends MonitorEnv {
  INBOUND_EMAIL_HMAC_SECRET: string;
  RETRY_DELAYS_MS?: number[];
}

export interface ForwardableEmailMessage {
  readonly from: string;
  readonly to: string;
  readonly headers: Headers;
  readonly raw: ReadableStream<Uint8Array>;
  readonly rawSize: number;
  setReject(reason: string): void;
  forward(rcptTo: string, headers?: Headers): Promise<void>;
}

export interface ExecutionContext {
  waitUntil(promise: Promise<unknown>): void;
  passThroughOnException(): void;
}

const MAX_EMAIL_BYTES = 25 * 1024 * 1024; // 25 MB guard
const RECIPIENT_LOCAL_PART = /^in\+[A-Za-z0-9_-]{8,64}$/;
const DEFAULT_RETRY_DELAYS = [1000, 4000, 16000];
// Rate limited or timed out: transient, so retry instead of bouncing (#556).
const RETRYABLE_4XX = new Set([408, 429]);

export function parseLocalPart(recipient: string): string {
  const trimmed = recipient.trim();
  const angleMatch = trimmed.match(/<([^>]+)>/);
  const addr = angleMatch ? angleMatch[1] : trimmed;
  const atIndex = addr.indexOf("@");
  return atIndex === -1 ? addr : addr.slice(0, atIndex);
}

export function maskRecipient(recipient: string): string {
  return recipient.replace(
    /^(in\+)([A-Za-z0-9_-]{1,4})[A-Za-z0-9_-]*(@.*)$/,
    "$1$2***$3"
  );
}

export async function handleEmail(
  message: ForwardableEmailMessage,
  env: Env,
  _ctx?: ExecutionContext
): Promise<void> {
  // 1. Size guard: drop >25 MB messages before reading or fetching
  if (message.rawSize > MAX_EMAIL_BYTES) {
    message.setReject("Message exceeds 25 MB limit");
    return;
  }

  // 2. Recipient guard: local part must match ^in\+[A-Za-z0-9_-]{8,64}$
  const localPart = parseLocalPart(message.to);
  if (!RECIPIENT_LOCAL_PART.test(localPart)) {
    message.setReject("Unknown recipient");
    return;
  }

  // 3. Read raw MIME body
  const buf = await new Response(message.raw).arrayBuffer();

  // 4. Sign body with shared HMAC secret
  const signature = await sign(buf, env.INBOUND_EMAIL_HMAC_SECRET);

  // 5. POST with retry policy
  const baseUrl = env.API_BASE_URL.replace(/\/+$/, "");
  const url = `${baseUrl}/ingest/email`;
  const delays = env.RETRY_DELAYS_MS ?? DEFAULT_RETRY_DELAYS;

  let lastError: unknown;
  let lastStatus = 500;

  for (let attempt = 1; attempt <= delays.length + 1; attempt++) {
    let retryAfterMs: number | undefined;
    try {
      const form = new FormData();
      form.append("recipient", message.to);
      form.append(
        "raw",
        new Blob([buf], { type: "message/rfc822" }),
        "message.eml"
      );

      const res = await fetch(url, {
        method: "POST",
        headers: {
          "X-Ingest-Signature": signature,
        },
        body: form,
      });

      if (res.ok) {
        console.log(
          JSON.stringify({
            to: maskRecipient(message.to),
            rawSize: message.rawSize,
            status: res.status,
            attempt,
          })
        );
        return;
      }

      if (res.status >= 500 || RETRYABLE_4XX.has(res.status)) {
        lastStatus = res.status;
        lastError = new Error(`HTTP ${res.status}: ${res.statusText}`);
        // Seconds form only; an HTTP-date falls back to the backoff delay.
        const retryAfter = Number(res.headers.get("Retry-After") ?? "");
        if (res.headers.has("Retry-After") && Number.isFinite(retryAfter) && retryAfter >= 0) {
          retryAfterMs = retryAfter * 1000;
        }
      } else {
        // 4xx permanent failure: do not retry
        const body = (await res
          .json()
          .catch(() => ({ title: "Rejected" }))) as { title?: string };
        const title = body?.title ?? "Rejected";
        message.setReject(title);
        console.log(
          JSON.stringify({
            to: maskRecipient(message.to),
            rawSize: message.rawSize,
            status: res.status,
            attempt,
          })
        );
        return;
      }
    } catch (err) {
      lastError = err;
    }

    if (attempt <= delays.length) {
      await new Promise((resolve) =>
        setTimeout(resolve, retryAfterMs ?? delays[attempt - 1])
      );
    }
  }

  console.log(
    JSON.stringify({
      to: maskRecipient(message.to),
      rawSize: message.rawSize,
      status: lastStatus,
      attempt: delays.length + 1,
    })
  );

  throw new Error(
    `ingest_email failed after ${delays.length + 1} attempts: ${
      lastError instanceof Error ? lastError.message : String(lastError)
    }`
  );
}

export default {
  async email(
    message: ForwardableEmailMessage,
    env: Env,
    ctx: ExecutionContext
  ): Promise<void> {
    return handleEmail(message, env, ctx);
  },

  // The production cron (wrangler.toml): uptime and counter alerts, src/monitor.ts (#658).
  async scheduled(_controller: unknown, env: Env, ctx: ExecutionContext): Promise<void> {
    ctx.waitUntil(monitor(env));
  },
};
