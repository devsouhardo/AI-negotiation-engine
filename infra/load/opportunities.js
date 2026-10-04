// GET /opportunities under 50 concurrent buyers: p95 < 500 ms, zero failed requests.
import { check, sleep } from "k6";
import { DURATION, THINK_S, VUS, getJson, metricsScenario, session } from "./lib.js";

export { sampleMetrics } from "./lib.js";

export const options = {
  scenarios: {
    opportunities: { executor: "constant-vus", vus: VUS, duration: DURATION },
    metrics: metricsScenario(DURATION),
  },
  thresholds: {
    "http_req_duration{name:opportunities}": ["p(95)<500"],
    http_req_failed: ["rate==0"],
  },
};

// The list screen's real queries: default, the open queue, and a second page.
const QUERIES = ["", "?status=open", "?limit=50&offset=50"];

export function setup() {
  return session(__ENV.EMAIL, __ENV.PASSWORD);
}

export default function (data) {
  const q = QUERIES[Math.floor(Math.random() * QUERIES.length)];
  const body = getJson(`/opportunities${q}`, data, "opportunities");
  if (body) check(body, { "has items": (b) => Array.isArray(b.items) });
  sleep(THINK_S);
}
