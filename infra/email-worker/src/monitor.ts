// Uptime and counter alerts for production (#658). Cloudflare runs this every five minutes (the cron in
// wrangler.toml), off the server the stack runs on, so a dead host still pages. The rules mirror
// docs/runbooks/alerts.md. Their state lives in KV, so a rule emails when it fires, every six hours while it keeps
// firing, and once when it resolves. Mail goes out through Resend; every setting is a worker secret from Doppler.

export interface MonitorEnv {
  API_BASE_URL: string;
  WEB_BASE_URL?: string;
  METRICS_TOKEN?: string;
  RESEND_API_KEY?: string;
  ALERT_EMAIL_TO?: string;
  ALERT_EMAIL_FROM?: string;
  MONITOR_STATE?: KVNamespace;
}

type Fetcher = (input: RequestInfo | URL, init?: RequestInit) => Promise<Response>;
type Finding = { rule: string; failing: boolean; detail: string; holdMinutes?: number };
type State = Record<string, { since: number; alertedAt?: number }>;
type Metrics = {
  dead_jobs: number;
  oldest_queued_seconds: number;
  worker_last_seen_seconds: number;
  requests_5m?: number;
  server_errors_5m?: number;
};

const STATE_KEY = "alert-state";
const MINUTE_MS = 60_000;
const REMIND_MS = 6 * 60 * MINUTE_MS;
const REQUEST_TIMEOUT_MS = 10_000;
// Cron runs start a few milliseconds early or late, so a 15-minute hold would otherwise
// miss its fourth sighting by a hair and page five minutes late.
const SCHEDULE_SLACK_MS = 30_000;

async function get(fetcher: Fetcher, url: string, headers: Record<string, string> = {}): Promise<Response | string> {
  try {
    return await fetcher(url, { headers, signal: AbortSignal.timeout(REQUEST_TIMEOUT_MS) });
  } catch (error) {
    return error instanceof Error ? error.message : String(error);
  }
}

function answered(rule: string, response: Response | string): Finding {
  if (typeof response === "string") return { rule, failing: true, detail: response };
  return { rule, failing: !response.ok, detail: `HTTP ${response.status}` };
}

export async function evaluate(env: MonitorEnv, fetcher: Fetcher): Promise<Finding[]> {
  const api = env.API_BASE_URL.replace(/\/+$/, "");
  const findings = [answered("API not ready", await get(fetcher, `${api}/readyz?deep=1`))];
  if (env.WEB_BASE_URL) findings.push(answered("Web app down", await get(fetcher, env.WEB_BASE_URL)));

  const response = await get(fetcher, `${api}/metrics-lite`, { "x-metrics-token": env.METRICS_TOKEN ?? "" });
  const readable = answered("Metrics unreadable", response);
  findings.push(readable);
  // Unreadable counters leave their rules' state as it was rather than resolving them.
  if (readable.failing || typeof response === "string") return findings;

  const m = (await response.json()) as Metrics;
  const requests = m.requests_5m ?? 0;
  const errors = m.server_errors_5m ?? 0;
  findings.push(
    { rule: "Dead jobs present", failing: m.dead_jobs > 0, detail: `dead_jobs ${m.dead_jobs}`, holdMinutes: 15 },
    { rule: "Queue backing up", failing: m.oldest_queued_seconds > 900, detail: `oldest_queued_seconds ${m.oldest_queued_seconds}` },
    { rule: "Worker silent", failing: m.worker_last_seen_seconds > 120, detail: `worker_last_seen_seconds ${m.worker_last_seen_seconds}` },
    { rule: "API 5xx rate above 1%", failing: errors > 0 && errors > 0.01 * requests, detail: `${errors} of ${requests} responses in 5 minutes` },
  );
  return findings;
}

export function step(previous: State, findings: Finding[], now: number): { state: State; firing: Finding[]; resolved: Finding[] } {
  const state: State = { ...previous };
  const firing: Finding[] = [];
  const resolved: Finding[] = [];
  for (const finding of findings) {
    const prior = previous[finding.rule];
    if (!finding.failing) {
      if (prior?.alertedAt !== undefined) resolved.push(finding);
      delete state[finding.rule];
      continue;
    }
    const current = { since: prior?.since ?? now, alertedAt: prior?.alertedAt };
    const held = now - current.since + SCHEDULE_SLACK_MS >= (finding.holdMinutes ?? 0) * MINUTE_MS;
    if (held && (current.alertedAt === undefined || now - current.alertedAt >= REMIND_MS)) {
      firing.push(finding);
      current.alertedAt = now;
    }
    state[finding.rule] = current;
  }
  return { state, firing, resolved };
}

async function send(env: MonitorEnv, fetcher: Fetcher, subject: string, findings: Finding[]): Promise<void> {
  if (!env.RESEND_API_KEY || !env.ALERT_EMAIL_TO || !env.ALERT_EMAIL_FROM) {
    console.error(JSON.stringify({ monitor: "alert email not configured", subject }));
    return;
  }
  const text = [
    ...findings.map((f) => `${f.rule}: ${f.detail}`),
    "",
    `API: ${env.API_BASE_URL}`,
    "What each rule means and what to do: docs/runbooks/alerts.md",
  ].join("\n");
  const response = await fetcher("https://api.resend.com/emails", {
    method: "POST",
    headers: { authorization: `Bearer ${env.RESEND_API_KEY}`, "content-type": "application/json" },
    body: JSON.stringify({ from: env.ALERT_EMAIL_FROM, to: env.ALERT_EMAIL_TO.split(","), subject, text }),
  });
  if (!response.ok) console.error(JSON.stringify({ monitor: "alert email failed", status: response.status, subject }));
}

export async function monitor(env: MonitorEnv, fetcher: Fetcher = fetch, now: number = Date.now()): Promise<void> {
  if (!env.MONITOR_STATE) {
    console.log(JSON.stringify({ monitor: "skipped: no MONITOR_STATE binding" }));
    return;
  }
  const findings = await evaluate(env, fetcher);
  const previous = JSON.parse((await env.MONITOR_STATE.get(STATE_KEY)) ?? "{}") as State;
  const { state, firing, resolved } = step(previous, findings, now);
  if (firing.length > 0) await send(env, fetcher, `APRON alert: ${firing.map((f) => f.rule).join(", ")}`, firing);
  if (resolved.length > 0) await send(env, fetcher, `APRON resolved: ${resolved.map((f) => f.rule).join(", ")}`, resolved);
  await env.MONITOR_STATE.put(STATE_KEY, JSON.stringify(state));
  console.log(JSON.stringify({ monitor: Object.fromEntries(findings.map((f) => [f.rule, f.failing ? f.detail : "ok"])) }));
}
