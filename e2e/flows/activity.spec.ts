import { test, expect } from "../fixtures";

// Flow: runs, audit and the tool matrix (issue 273). The seed carries the mock's agent runs
// (apps/api/app/seed/harbor_fresh.py _AGENT_RUNS), including the quarantined inbound email.
test.describe("activity", () => {
  test("seed activity shows the quarantined email run as blocked and the matrix rows", async ({ buyer }) => {
    await buyer.goto("/activity");
    const quarantined = buyer.getByRole("row", { name: /quarantined/i });
    await expect(quarantined).toContainText("blocked");
    await expect(quarantined).toContainText("eml_unwrap");
    await expect(quarantined).toHaveAttribute("data-status", "blocked");
    await expect(buyer.getByRole("row", { name: /send_supplier_message \(denied\)/ })).toBeVisible();

    await buyer.goto("/activity?run_status=blocked");
    for (const row of await buyer.getByTestId(/^run-row-/).all()) {
      await expect(row).toHaveAttribute("data-status", "blocked");
    }

    await buyer.goto("/activity?tab=tools");
    await expect(buyer.getByTestId("tool-row-create_po")).toContainText(/never/i);
    await expect(buyer.getByTestId("tool-row-send_supplier_message")).toContainText(/via control plane/i);
    await expect(buyer.getByTestId("tool-row-pdf_parse")).toContainText(/yes/);
  });

  test("audit deep link filters by entity", async ({ buyer, buyerApi }) => {
    const negotiations = await buyerApi.json<{ items: Array<{ id: string }> }>("GET", "/negotiations");
    const id = negotiations.items[0]?.id;
    if (id === undefined) throw new Error("The seed has no negotiation");
    await buyer.goto(`/activity?tab=audit&entity_type=negotiation&entity_id=${id}`);
    await expect(buyer.getByLabel(/entity type/i)).toHaveValue("negotiation");
    await expect(buyer.getByLabel(/entity id/i)).toHaveValue(id);
    const rows = buyer.getByTestId(/^audit-row-/);
    if ((await rows.count()) > 0) {
      await expect(rows.first()).toContainText("negotiation");
    } else {
      await expect(buyer.getByText("No audit rows match.")).toBeVisible();
    }
  });
});
