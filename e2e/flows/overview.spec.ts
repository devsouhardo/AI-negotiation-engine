import type { components } from "../../apps/web/src/api/types";
import { test, expect } from "../fixtures";

type SavingsSummary = components["schemas"]["SavingsSummary"];
type Approval = components["schemas"]["ApprovalOut"];

function formatSavings(value: string): string {
  const separator = value.indexOf(".");
  const whole = separator === -1 ? value : value.slice(0, separator);
  const fraction = separator === -1 ? "" : value.slice(separator);
  return `${whole.replace(/\B(?=(\d{3})+(?!\d))/g, ",")}${fraction}`;
}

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
    formatSavings(summary.identified),
  );
  await expect(buyer.getByTestId("kpi-value-probable")).toHaveText(
    formatSavings(summary.identified_probable),
  );
  await expect(buyer.getByTestId("kpi-value-asked")).toHaveText(
    formatSavings(summary.asked),
  );
  await expect(buyer.getByTestId("kpi-value-agreed")).toHaveText(
    formatSavings(summary.agreed),
  );
  await expect(buyer.getByTestId("kpi-value-realized")).toHaveText(
    formatSavings(summary.realized),
  );

  const approvalRow = buyer.getByTestId(`needs-you-approval-${approval.id}`);
  await expect(approvalRow).toBeVisible();
  await expect(approvalRow).toHaveAttribute(
    "href",
    approval.subject_type === "negotiation_message"
      ? `/negotiations/${approval.subject_id}`
      : `/${approval.subject_type}/${approval.subject_id}`,
  );
});
