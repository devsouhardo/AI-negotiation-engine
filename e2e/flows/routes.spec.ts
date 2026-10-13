import { readFile } from "node:fs/promises";
import path from "node:path";
import type { Page, Response } from "@playwright/test";
import type { components } from "../../apps/web/src/api/types";
import { test, expect } from "../fixtures";
import type { Api } from "../helpers/api";
import { DocumentsPage } from "./pages/documents";
import { fetchRouteParamIds, resolveRoutePath } from "../route-params";

type Role = "buyer" | "admin";
type Finding = { status: number; method: string; path: string };
type DeniedResponse = { response: Response; route: string };

const ROUTE_TREE = path.resolve(import.meta.dirname, "../../apps/web/src/routeTree.gen.ts");
const MAPPING_FIXTURE = path.resolve(import.meta.dirname, "fixtures/netsuite_po_export.csv");
const ACCESS_MESSAGE = /admin only|requires role admin|forbidden/i;

function routePaths(source: string): string[] {
  const paths: string[] = [];
  for (const match of source.matchAll(/^\s*path:\s*['"]([^'"]+)['"],?$/gm)) {
    const route = match[1];
    if (route !== undefined) paths.push(route);
  }
  return [...new Set(paths)];
}

async function responseProblem(response: Response): Promise<components["schemas"]["ProblemDetails"]> {
  const contentType = response.headers()["content-type"] ?? "";
  expect(contentType).toContain("application/problem+json");
  return (await response.json()) as components["schemas"]["ProblemDetails"];
}

async function sweepRoutes(
  page: Page,
  api: Api,
  role: Role,
  allow: (status: number, path: RegExp) => void,
): Promise<void> {
  const tree = await readFile(ROUTE_TREE, "utf8");
  const paths = routePaths(tree);
  expect(paths.length, "routeTree.gen.ts must contain registered routes").toBeGreaterThan(0);

  const seededIds = await fetchRouteParamIds(api);
  // The document mapping screen needs a fresh, unprocessed CSV. Uploading through the real
  // page returns its API-created id, just as the seeded list calls below supply their ids.
  const documents = new DocumentsPage(page);
  await documents.goto();
  const documentId = await documents.upload(MAPPING_FIXTURE);
  const routeIds = { ...seededIds, documentId };

  if (role === "buyer") allow(403, /^\/settings$/);

  const unexpected: Finding[] = [];
  const forbidden: DeniedResponse[] = [];
  let activeRoute = "";
  page.on("response", (response) => {
    const status = response.status();
    if (status < 400) return;
    const url = new URL(response.url());
    if (role === "buyer" && status === 403 && url.pathname === "/settings") {
      forbidden.push({ response, route: activeRoute });
      return;
    }
    unexpected.push({ status, method: response.request().method(), path: url.pathname });
  });

  for (const template of paths) {
    activeRoute = template;
    const route = resolveRoutePath(template, routeIds);
    const findingStart = unexpected.length;
    const forbiddenStart = forbidden.length;
    await page.goto(route);
    await page.waitForLoadState("networkidle");

    const deniedForRoute = forbidden.slice(forbiddenStart);
    if (deniedForRoute.length > 0) {
      await expect(page.getByText(ACCESS_MESSAGE).first()).toBeVisible();
    }

    const mains = page.locator("main");
    const mainCount = await mains.count();
    expect(mainCount, `${template} must render a main landmark`).toBeGreaterThan(0);
    const mainContents: string[] = [];
    for (let index = 0; index < mainCount; index += 1) {
      const main = mains.nth(index);
      await expect(main, `${template} main landmark ${index + 1} must be visible`).toBeVisible();
      const content = (await main.innerText()).trim();
      expect(content.length, `${template} rendered an empty main landmark ${index + 1}`).toBeGreaterThan(0);
      mainContents.push(content);
    }
    const content = mainContents.join("\n");

    const routeFindings = unexpected.slice(findingStart);
    expect(
      routeFindings,
      `${template} made a response with status 400 or above: ${routeFindings
        .map((finding) => `${finding.method} ${finding.path} -> ${finding.status}`)
        .join(", ")}`,
    ).toEqual([]);

    for (const denied of deniedForRoute) {
      const problem = await responseProblem(denied.response);
      expect(problem.status, `${template} must return a 403 problem details response`).toBe(403);
      expect(
        content,
        `${denied.route} must render its access message for a buyer denied by ${denied.response.url()}`,
      ).toMatch(ACCESS_MESSAGE);
    }
  }
}

// One test visits every route (about 40, each waiting for network idle), so it outgrows the
// 60s default on a CI runner; give it room for the route count rather than per-route speed.
test("every route renders for buyer", async ({ buyer, buyerApi, allow }) => {
  test.setTimeout(180_000);
  await sweepRoutes(buyer, buyerApi, "buyer", allow);
});

test("every route renders for admin", async ({ admin, adminApi, allow }) => {
  test.setTimeout(180_000);
  await sweepRoutes(admin, adminApi, "admin", allow);
});
