import { test as base, expect, type Browser, type BrowserContext, type Page } from "@playwright/test";
import { Api, freshSeed } from "../helpers/api";
import { watchPage, type NetworkFinding } from "../helpers/guard";
import { hasRole, type Role } from "../helpers/env";
import { statePath } from "../helpers/session";

// Every page in every spec is watched: a console error or a non-2xx response fails the test unless the
// test declared it with allow(). This is what "no 4xx or 5xx anywhere" means in practice.
type Allow = Array<{ status: number; path: RegExp }>;

type Fixtures = {
  seededFile: void;
  allow: (status: number, path: RegExp) => void;
  buyer: Page;
  admin: Page;
  otherAdmin: Page;
  operator: Page;
  noOrg: Page;
  buyerApi: Api;
  adminApi: Api;
  otherAdminApi: Api;
  operatorApi: Api;
  anonApi: Api;
};

const opened: Array<{ page: Page; findings: NetworkFinding[]; context: BrowserContext }> = [];
let seededFor: string | undefined;

async function open(browser: Browser, role: Role, allow: Allow): Promise<Page> {
  if (!hasRole(role)) base.skip(true, `no credentials for role ${role}`);
  const context = await browser.newContext({ storageState: statePath(role) });
  const page = await context.newPage();
  const { findings } = watchPage(page, allow);
  opened.push({ page, findings, context });
  return page;
}

function allowList(testInfo: unknown): Allow {
  const t = testInfo as { __allow?: Allow };
  t.__allow ??= [];
  return t.__allow;
}

export const test = base.extend<Fixtures>({
  // Every spec file starts from exactly the seed, so no flow depends on what an earlier file created or
  // walked (the journey and the negotiation spec both walk the seeded Meridian negotiation). Tests inside
  // one file share state in order; a retry runs in a fresh worker and reseeds first.
  seededFile: [
    async ({}, use, testInfo) => {
      if (seededFor !== testInfo.file) {
        await freshSeed();
        seededFor = testInfo.file;
      }
      await use();
    },
    { auto: true },
  ],
  allow: async ({}, use, testInfo) => {
    const list = allowList(testInfo);
    await use((status, path) => list.push({ status, path }));
  },
  buyer: async ({ browser }, use, testInfo) => {
    await use(await open(browser, "buyer", allowList(testInfo)));
  },
  admin: async ({ browser }, use, testInfo) => {
    await use(await open(browser, "admin", allowList(testInfo)));
  },
  otherAdmin: async ({ browser }, use, testInfo) => {
    await use(await open(browser, "otherAdmin", allowList(testInfo)));
  },
  operator: async ({ browser }, use, testInfo) => {
    await use(await open(browser, "operator", allowList(testInfo)));
  },
  noOrg: async ({ browser }, use, testInfo) => {
    await use(await open(browser, "noOrg", allowList(testInfo)));
  },
  buyerApi: async ({}, use) => {
    await use(await Api.as("buyer"));
  },
  adminApi: async ({}, use) => {
    await use(await Api.as("admin"));
  },
  otherAdminApi: async ({}, use) => {
    if (!hasRole("otherAdmin")) base.skip(true, "no credentials for role otherAdmin");
    await use(await Api.as("otherAdmin"));
  },
  operatorApi: async ({}, use) => {
    if (!hasRole("operator")) base.skip(true, "no credentials for role operator");
    await use(await Api.as("operator"));
  },
  anonApi: async ({}, use) => {
    await use(Api.anonymous());
  },
});

test.afterEach(async ({}, testInfo) => {
  const all = opened.flatMap((o) => o.findings.map((f) => `${f.kind}: ${f.detail}`));
  for (const o of opened) await o.context.close();
  opened.length = 0;
  if (all.length) {
    testInfo.annotations.push({ type: "findings", description: all.join("\n") });
    expect(all, `console errors or non-2xx responses:\n${all.join("\n")}`).toEqual([]);
  }
});

export { expect };
