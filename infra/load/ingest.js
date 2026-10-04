// POST /ingest/email: p95 < 300 ms for the accept path (store + enqueue; the parse pipeline runs
// later on the worker), zero failed requests. Every message has a fresh Message-ID, so each one
// is a 201 and each starts the document pipeline on the worker, model classification included, so
// a run spends model calls and leaves a queue behind it (about five jobs per email). The API allows 60 unauthenticated requests/minute per
// client IP (app/middleware/limits.py), shared with the /metrics-lite sampler (12/minute), so
// RATE is per minute and defaults under that.
import http from "k6/http";
import crypto from "k6/crypto";
import { check, fail } from "k6";
import { BASE_URL, DURATION, metricsScenario } from "./lib.js";

export { sampleMetrics } from "./lib.js";

const SECRET = __ENV.INGEST_SECRET;
const ADDRESS = __ENV.INGEST_ADDRESS;

export const options = {
  scenarios: {
    ingest: {
      executor: "constant-arrival-rate",
      rate: Number(__ENV.RATE || 45),
      timeUnit: "1m",
      duration: DURATION,
      preAllocatedVUs: 20,
    },
    metrics: metricsScenario(DURATION),
  },
  thresholds: {
    "http_req_duration{name:ingest}": ["p(95)<300"],
    http_req_failed: ["rate==0"],
  },
};

export function setup() {
  if (!SECRET || !ADDRESS) fail("set INGEST_SECRET and INGEST_ADDRESS (in+<key>@<INBOUND_EMAIL_DOMAIN>)");
}

export default function () {
  const id = `${Date.now()}.${__VU}.${__ITER}@load.apron.test`;
  const raw = [
    "From: Load Test Supplier <quotes@load.apron.test>",
    `To: ${ADDRESS}`,
    `Message-ID: <${id}>`,
    `Date: ${new Date().toUTCString()}`,
    "Subject: Load test quote",
    "Content-Type: text/plain; charset=utf-8",
    "",
    "Load test message. Nitrile gloves, medium, box of 100: 4.10 EUR per box.",
    "",
  ].join("\r\n");
  const res = http.post(
    `${BASE_URL}/ingest/email`,
    { recipient: ADDRESS, raw: http.file(raw, "message.eml", "message/rfc822") },
    {
      headers: { "x-ingest-signature": `sha256=${crypto.hmac("sha256", SECRET, raw, "hex")}` },
      tags: { name: "ingest" },
    },
  );
  check(res, { "201 created": (r) => r.status === 201 });
}
