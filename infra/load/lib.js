// Shared env, auth and metrics-lite sampling for the k6 scripts in this folder.
import http from "k6/http";
import { check, fail, sleep } from "k6";
import { Trend } from "k6/metrics";

export const BASE_URL = (__ENV.BASE_URL || "http://localhost:8000").replace(/\/$/, "");
const AUTH_URL = (__ENV.AUTH_URL || "http://localhost:3001").replace(/\/$/, "");
const ORIGIN = (__ENV.WEB_URL || "http://localhost:5173").replace(/\/$/, "");
// JWTs are short lived (AUTH_JWT_TTL, 60 s in dev), so a session refreshes them well inside that.
const TOKEN_REFRESH_MS = Number(__ENV.TOKEN_REFRESH_S || 30) * 1000;

export const VUS = Number(__ENV.VUS || 50);
export const DURATION = __ENV.DURATION || "5m";
// Seconds between one buyer's requests. The API's token bucket (app/middleware/limits.py) allows
// 3,000 requests/minute per tenant (#557), so 50 buyers on one tenant fit at 1 s or slower.
export const THINK_S = Number(__ENV.THINK_S || 6);

// setup(): a static TOKEN wins; otherwise sign in once (sign-in is rate limited per IP) and hand
// the session cookie to every VU, which mints its own JWTs from /api/auth/token (not rate limited).
export function session(email, password) {
  if (__ENV.TOKEN) return { token: __ENV.TOKEN };
  if (!email || !password) fail("set TOKEN, or EMAIL and PASSWORD for a seeded account");
  const res = http.post(`${AUTH_URL}/api/auth/sign-in/email`, JSON.stringify({ email, password }), {
    headers: { "content-type": "application/json", origin: ORIGIN },
    tags: { name: "auth" },
  });
  if (res.status !== 200) fail(`sign-in failed: HTTP ${res.status}`);
  const cookie = Object.entries(res.cookies)
    .map(([name, values]) => `${name}=${values[0].value}`)
    .join("; ");
  return { cookie };
}

let cached = { token: "", at: 0 };

export function authHeaders(data) {
  if (data.token) return { authorization: `Bearer ${data.token}` };
  if (Date.now() - cached.at > TOKEN_REFRESH_MS) {
    const res = http.get(`${AUTH_URL}/api/auth/token`, {
      headers: { cookie: data.cookie },
      tags: { name: "auth" },
    });
    if (res.status !== 200) fail(`token refresh failed: HTTP ${res.status}`);
    cached = { token: res.json("token"), at: Date.now() };
  }
  return { authorization: `Bearer ${cached.token}` };
}

// Returns the parsed body, or null on a non-200 (counted by http_req_failed, not thrown, so a
// failing VU keeps its pacing instead of hot-looping).
export function getJson(path, data, name) {
  const res = http.get(`${BASE_URL}${path}`, { headers: authHeaders(data), tags: { name } });
  return check(res, { [`${name} 200`]: (r) => r.status === 200 }) ? res.json() : null;
}

// A scenario for a one-VU sampler of /metrics-lite; peak queue depth lands in the summary as
// queued_jobs max. Loopback callers need no token; staging needs METRICS_TOKEN.
export function metricsScenario(duration) {
  return { executor: "constant-vus", vus: 1, duration, exec: "sampleMetrics", tags: { name: "metrics" } };
}

const queuedJobs = new Trend("queued_jobs");

export function sampleMetrics() {
  const headers = __ENV.METRICS_TOKEN ? { "x-metrics-token": __ENV.METRICS_TOKEN } : {};
  const res = http.get(`${BASE_URL}/metrics-lite`, { headers, tags: { name: "metrics" } });
  if (res.status === 200) queuedJobs.add(res.json("queued_jobs"));
  sleep(5); // the endpoint caches for 10 s
}
