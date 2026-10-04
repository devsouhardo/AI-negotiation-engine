// GET /compare under 50 concurrent buyers: p95 < 800 ms, zero failed requests.
import { check, fail, sleep } from "k6";
import { DURATION, THINK_S, VUS, getJson, metricsScenario, session } from "./lib.js";

export { sampleMetrics } from "./lib.js";

export const options = {
  scenarios: {
    compare: { executor: "constant-vus", vus: VUS, duration: DURATION },
    metrics: metricsScenario(DURATION),
  },
  thresholds: {
    "http_req_duration{name:compare}": ["p(95)<800"],
    http_req_failed: ["rate==0"],
  },
};

export function setup() {
  const data = session(__ENV.EMAIL, __ENV.PASSWORD);
  const rfqs = getJson("/rfqs", data, "setup")?.items;
  if (!rfqs) fail("GET /rfqs failed");
  const queries = rfqs.map((r) => `rfq_id=${r.id}`);
  for (const r of rfqs) {
    for (const line of r.lines) queries.push(`canonical_item_id=${line.canonical_item_id}`);
  }
  if (!queries.length) throw new Error("no RFQs to compare; seed the tenant first");
  return { ...data, queries: [...new Set(queries)] };
}

export default function (data) {
  const q = data.queries[Math.floor(Math.random() * data.queries.length)];
  const body = getJson(`/compare?${q}`, data, "compare");
  if (body) check(body, { "has rows": (b) => Array.isArray(b.rows) });
  sleep(THINK_S);
}
