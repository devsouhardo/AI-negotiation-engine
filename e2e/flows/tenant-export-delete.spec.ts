import { createHash } from "node:crypto";
import { inflateRawSync } from "node:zlib";
import { test, expect } from "../fixtures";

// Flow: export before delete (issue 29). No screen exposes export or delete yet, so these are API flows
// through the real admin endpoints. Order matters: the file starts from the reseed, which wipes
// tenant_export, so the delete test runs while no export exists and can only ever be refused. A
// successful delete is not proven here: it would destroy the shared Harbor Fresh seed, and the stack has
// no route to provision a throwaway tenant.

type ExportRecord = {
  id: string;
  status: string;
  storage_key: string | null;
  manifest_sha256: string | null;
  row_counts: Record<string, number> | null;
  download_url: string | null;
};

type Manifest = {
  tenant_id: string;
  row_counts: Record<string, number>;
  tables: Record<string, { path: string; row_count: number; sha256: string }>;
};

// Tables the Harbor Fresh seed fills. The export must carry every one of them; the full list is the
// API's own tenant-table set, which the manifest and the export record must agree on.
const SEEDED_TABLES = [
  "supplier",
  "site",
  "canonical_item",
  "catalog_item",
  "item_pack",
  "supplier_quote",
  "quote_line",
  "contract",
  "invoice",
  "invoice_line",
  "supplier_contact",
  "rfq",
  "rfq_line",
  "approval",
  "audit_log",
  "negotiation",
  "opportunity",
  "price_observation",
  "evidence",
];

// Reads every member of a small, non-zip64 archive (what Python's zipfile writes for a tenant export).
function unzip(buf: Buffer): Map<string, Buffer> {
  const eocd = buf.lastIndexOf(Buffer.from([0x50, 0x4b, 0x05, 0x06]));
  if (eocd < 0) throw new Error("export archive has no end of central directory");
  const members = new Map<string, Buffer>();
  let at = buf.readUInt32LE(eocd + 16);
  for (let i = buf.readUInt16LE(eocd + 10); i > 0; i--) {
    const method = buf.readUInt16LE(at + 10);
    const size = buf.readUInt32LE(at + 20);
    const nameLen = buf.readUInt16LE(at + 28);
    const local = buf.readUInt32LE(at + 42);
    const name = buf.toString("utf8", at + 46, at + 46 + nameLen);
    const start = local + 30 + buf.readUInt16LE(local + 26) + buf.readUInt16LE(local + 28);
    const data = buf.subarray(start, start + size);
    members.set(name, method === 8 ? inflateRawSync(data) : Buffer.from(data));
    at += 46 + nameLen + buf.readUInt16LE(at + 30) + buf.readUInt16LE(at + 32);
  }
  return members;
}

const sha256 = (b: Buffer) => createHash("sha256").update(b).digest("hex");

test.describe("tenant-export-delete", () => {
  test("delete without a fresh export is 409", async ({ adminApi }) => {
    // Safety first: a completed export would let this delete through and wipe the shared seed.
    const before = await adminApi.json<ExportRecord[]>("GET", "/tenant/exports");
    expect(before.filter((e) => e.status === "completed"), "a completed export exists: refusing to send a delete").toEqual([]);

    // The exact slug passes the confirmation check, so the refusal is the export gate itself.
    const problem = await adminApi.expectProblem("POST", "/tenant/delete", 409, { confirm: "harbor-fresh" });
    expect(problem.type).toBe("export_required");
    expect(problem.status).toBe(409);

    // Nothing was queued: the tenant is still there with its seed.
    const suppliers = await adminApi.json<{ total: number }>("GET", "/suppliers");
    expect(suppliers.total).toBeGreaterThan(0);
  });

  test("buyer cannot export or delete", async ({ buyerApi, adminApi }) => {
    for (const [method, path, body] of [
      ["POST", "/tenant/export", undefined],
      ["GET", "/tenant/exports", undefined],
      ["POST", "/tenant/delete", { confirm: "harbor-fresh" }],
    ] as const) {
      const problem = await buyerApi.expectProblem(method, path, 403, body);
      expect(problem.type, `${method} ${path}`).toBe("forbidden");
    }
    // The buyer's refused export left no record behind.
    expect(await adminApi.json<ExportRecord[]>("GET", "/tenant/exports")).toEqual([]);
  });

  test("export produces a manifest with every table", async ({ adminApi }) => {
    const queued = await adminApi.json<{ export_id: string; status: string }>("POST", "/tenant/export");
    expect(queued.status).toBe("queued");
    await adminApi.runJobs();

    const exports = await adminApi.json<ExportRecord[]>("GET", "/tenant/exports");
    const record = exports.find((e) => e.id === queued.export_id);
    expect(record?.status).toBe("completed");
    if (!record?.download_url || !record.row_counts) throw new Error(`export not downloadable: ${JSON.stringify(record)}`);

    // The archive behind the presigned URL carries the manifest the record fingerprints.
    const res = await fetch(record.download_url);
    expect(res.status).toBe(200);
    const files = unzip(Buffer.from(await res.arrayBuffer()));
    const manifestBytes = files.get("manifest.json");
    if (!manifestBytes) throw new Error(`manifest.json missing from archive: ${[...files.keys()].join(", ")}`);
    expect(sha256(manifestBytes)).toBe(record.manifest_sha256);
    const manifest = JSON.parse(manifestBytes.toString("utf8")) as Manifest;

    // Every tenant table the API knows is listed, with the same counts the record reports.
    expect(manifest.row_counts).toEqual(record.row_counts);
    expect(Object.keys(manifest.tables).sort()).toEqual(Object.keys(record.row_counts).sort());
    expect(Object.keys(manifest.tables)).toEqual(expect.arrayContaining([...SEEDED_TABLES, "tenant_export"]));
    for (const table of SEEDED_TABLES) expect(manifest.tables[table]?.row_count, table).toBeGreaterThan(0);

    // Each table's file is in the archive, hashes to the manifest's sha256 and holds that many rows.
    for (const [table, entry] of Object.entries(manifest.tables)) {
      const body = files.get(entry.path);
      expect(body, `${table} file ${entry.path}`).toBeDefined();
      if (!body) continue;
      expect(sha256(body), `${table} sha256`).toBe(entry.sha256);
      expect(body.toString("utf8").split("\n").filter(Boolean).length, `${table} rows`).toBe(entry.row_count);
    }

    // Product outcome: the export holds exactly the suppliers the product shows.
    const suppliers = await adminApi.json<{ total: number }>("GET", "/suppliers");
    expect(manifest.row_counts.supplier).toBe(suppliers.total);
  });
});
