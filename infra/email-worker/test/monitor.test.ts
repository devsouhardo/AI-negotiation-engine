import { describe, expect, it } from "vitest";
import { monitor, type MonitorEnv } from "../src/monitor.js";

const HEALTHY = { dead_jobs: 0, queued_jobs: 0, oldest_queued_seconds: 0, worker_last_seen_seconds: 5, requests_5m: 200, server_errors_5m: 0 };
const MINUTE = 60_000;

type Sent = { subject: string; text: string };

// A production-shaped stack whose answers each test changes, and an in-memory KV.
function harness() {
  const store = new Map<string, string>();
  const sent: Sent[] = [];
  const state = { ready: 200, web: 200, metrics: { ...HEALTHY } as Record<string, number>, down: false };
  const fetcher = async (input: RequestInfo | URL, init?: RequestInit): Promise<Response> => {
    const url = String(input);
    if (url === "https://api.resend.com/emails") {
      sent.push(JSON.parse(String(init?.body)) as Sent);
      return new Response("{}", { status: 200 });
    }
    if (state.down) throw new TypeError("fetch failed");
    if (url.endsWith("/readyz?deep=1")) return new Response("{}", { status: state.ready });
    if (url.endsWith("/metrics-lite")) {
      const token = new Headers(init?.headers).get("x-metrics-token");
      return token === "metrics-token" ? Response.json(state.metrics) : new Response("", { status: 403 });
    }
    return new Response("", { status: state.web });
  };
  const env: MonitorEnv = {
    API_BASE_URL: "https://api.example.test/",
    WEB_BASE_URL: "https://app.example.test",
    METRICS_TOKEN: "metrics-token",
    RESEND_API_KEY: "re_test",
    ALERT_EMAIL_TO: "ops@example.test",
    ALERT_EMAIL_FROM: "APRON alerts <alerts@example.test>",
    MONITOR_STATE: {
      get: async (key: string) => store.get(key) ?? null,
      put: async (key: string, value: string) => void store.set(key, value),
    } as unknown as KVNamespace,
  };
  const run = (now: number) => monitor(env, fetcher, now);
  return { state, sent, run };
}

describe("monitor", () => {
  it("sends nothing while everything is healthy", async () => {
    const { sent, run } = harness();
    await run(0);
    await run(5 * MINUTE);
    expect(sent).toEqual([]);
  });

  it("fires once, reminds after six hours, and resolves", async () => {
    const { state, sent, run } = harness();
    state.metrics.worker_last_seen_seconds = 600;
    await run(0);
    await run(5 * MINUTE);
    expect(sent.map((m) => m.subject)).toEqual(["APRON alert: Worker silent"]);

    await run(6 * 60 * MINUTE);
    expect(sent).toHaveLength(2);

    state.metrics.worker_last_seen_seconds = 5;
    await run(6 * 60 * MINUTE + 5 * MINUTE);
    expect(sent.at(-1)?.subject).toBe("APRON resolved: Worker silent");
  });

  it("waits fifteen minutes before a dead job pages", async () => {
    const { state, sent, run } = harness();
    state.metrics.dead_jobs = 2;
    await run(0);
    await run(10 * MINUTE);
    expect(sent).toEqual([]);
    // Cron runs drift by milliseconds: the fourth sighting, a hair under 15 minutes after the first, pages.
    await run(15 * MINUTE - 120);
    expect(sent.map((m) => m.subject)).toEqual(["APRON alert: Dead jobs present"]);
  });

  it("pages when the API, the web app or the 5xx rate fails", async () => {
    const { state, sent, run } = harness();
    state.ready = 503;
    state.web = 502;
    state.metrics.server_errors_5m = 5;
    await run(0);
    expect(sent[0]?.subject).toBe("APRON alert: API not ready, Web app down, API 5xx rate above 1%");
  });

  it("pages when the stack does not answer at all", async () => {
    const { state, sent, run } = harness();
    state.down = true;
    await run(0);
    expect(sent[0]?.subject).toBe("APRON alert: API not ready, Web app down, Metrics unreadable");
    expect(sent[0]?.text).toContain("fetch failed");
  });
});
