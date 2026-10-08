import type { components } from "../../apps/web/src/api/types";
import { formatMoney } from "../../apps/web/src/lib/format";
import { test, expect } from "../fixtures";

type SavingsSummary = components["schemas"]["SavingsSummary"];
type Approval = components["schemas"]["ApprovalOut"];

test("seed dashboard shows the mock's KPIs and needs-you items", async ({
  buyer,
  buyerApi,
}) => {
  const [summary, approvals] = await Promise.all([
    buyerApi.json<SavingsSummary>("GET", "/savings/summary"),
    buyerApi.json<Approval[]>("GET", "/approvals?status=pending"),
  ]);
  const approval = approvals[0];
  if (approval === undefined) throw new Error("The overview seed must include a pending approval");

  await buyer.goto("/");

  await expect(buyer.getByTestId("kpi-value-identified")).toHaveText(
    formatMoney(summary.identified),
  );
  await expect(buyer.getByTestId("kpi-value-probable")).toHaveText(
    formatMoney(summary.identified_probable),
  );
  await expect(buyer.getByTestId("kpi-value-asked")).toHaveText(
    formatMoney(summary.asked),
  );
  await expect(buyer.getByTestId("kpi-value-agreed")).toHaveText(
    formatMoney(summary.agreed),
  );
  await expect(buyer.getByTestId("kpi-value-realized")).toHaveText(
    formatMoney(summary.realized),
  );

  const approvalRow = buyer.getByTestId(`needs-you-approval-${approval.id}`);
  await expect(approvalRow).toBeVisible();
  await expect(approvalRow).toHaveAttribute(
    "href",
    approval.subject_link?.href ?? "/approvals",
  );
});

test("every needs-you and activity link opens a real screen (#589)", async ({
  buyer,
}) => {
  await buyer.goto("/");
  const rows = buyer.locator(
    '[data-testid^="needs-you-"][href], [data-testid^="activity-run-"][href]',
  );
  await expect(rows.first()).toBeVisible();
  const hrefs = new Set<string>();
  for (const row of await rows.all()) {
    const href = await row.getAttribute("href");
    if (href !== null) hrefs.add(href);
  }
  expect(hrefs.size).toBeGreaterThan(0);
  for (const href of hrefs) {
    await buyer.goto(href);
    await buyer.waitForLoadState("networkidle");
    await expect(
      buyer.getByRole("heading", { name: /^(Page not found|Not found)$/ }),
      href,
    ).toHaveCount(0);
  }
});
