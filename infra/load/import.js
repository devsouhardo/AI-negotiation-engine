// One 5,000-row PO import end to end (presign, PUT, document, mapping, import, poll): done in
// under 90 s. Run it alongside compare.js or opportunities.js so it lands during the read load.
// Needs an admin account (mappings are admin only); point it at a tenant whose data you can spare.
import http from "k6/http";
import { check, fail, sleep } from "k6";
import { Trend } from "k6/metrics";
import { BASE_URL, authHeaders, session } from "./lib.js";

const ROWS = Number(__ENV.ROWS || 5000);
const importSeconds = new Trend("import_seconds");

export const options = {
  scenarios: { import: { executor: "shared-iterations", vus: 1, iterations: 1, maxDuration: "5m" } },
  thresholds: {
    import_seconds: ["max<90"],
    http_req_failed: ["rate==0"],
  },
};

export function setup() {
  return session(__ENV.EMAIL, __ENV.PASSWORD);
}

function csv(runId) {
  const lines = ["po_number,ordered_at,supplier_name,description,quantity,unit_price,currency"];
  for (let i = 0; i < ROWS; i++) {
    const day = String((i % 28) + 1).padStart(2, "0");
    lines.push(
      `LOAD-${runId}-${Math.floor(i / 10)},2026-08-${day},Load Test Supplier ${i % 20},` +
        `Load test item ${i % 500},${(i % 9) + 1},${((i % 97) + 1) / 4},EUR`,
    );
  }
  return lines.join("\n") + "\n";
}

function post(path, data, body, name) {
  const res = http.post(`${BASE_URL}${path}`, JSON.stringify(body), {
    headers: { ...authHeaders(data), "content-type": "application/json" },
    tags: { name },
  });
  if (res.status >= 300) fail(`${name}: HTTP ${res.status} ${res.body}`);
  return res.json();
}

export default function (data) {
  const runId = Date.now();
  const body = csv(runId);
  const filename = `load-${runId}.csv`;
  const upload = post("/uploads", data, { filename, mime: "text/csv", size: body.length }, "upload");
  const put = http.put(upload.upload_url, body, { headers: { "content-type": "text/csv" }, tags: { name: "put" } });
  if (put.status !== 200) fail(`PUT to storage: HTTP ${put.status}`);
  const doc = post("/documents", data, { storage_key: upload.storage_key, filename }, "document");
  const mapping = post(
    "/import-mappings",
    data,
    {
      name: `load ${runId}`,
      template: "po",
      tax_convention: "exclusive",
      column_map: {
        po_number: "po_number",
        ordered_at: "ordered_at",
        supplier_name: "supplier_name",
        description: "description",
        quantity: "quantity",
        unit_price: "unit_price",
        currency: "currency",
      },
    },
    "mapping",
  );

  const started = Date.now();
  const id = post("/imports", data, { document_id: doc.id, mapping_id: mapping.id }, "import").id;
  let report = { status: "queued" };
  while (report.status === "queued" || report.status === "running") {
    if (Date.now() - started > 240000) {
      importSeconds.add(240); // a timeout must fail the threshold, not leave it empty
      fail(`import ${id} still ${report.status} after 240 s`);
    }
    sleep(1);
    const res = http.get(`${BASE_URL}/imports/${id}`, { headers: authHeaders(data), tags: { name: "poll" } });
    if (res.status !== 200) fail(`poll: HTTP ${res.status}`);
    report = res.json();
  }
  importSeconds.add((Date.now() - started) / 1000);
  console.log(`import ${id}: ${report.status} ${JSON.stringify(report.counts)} ${JSON.stringify(report.by_reason)}`);
  check(report, { "import done": (r) => r.status === "done", "no rejected rows": (r) => !r.counts.rejected });
}
