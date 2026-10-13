import { test, expect } from "../fixtures";

type Run = { id: string; kind: string; reason: string | null };

// Flow: runs, audit and what the AI may do (issues 273, 794). The seed carries the mock's agent runs
// (apps/api/app/seed/harbor_fresh.py _AGENT_RUNS), including the quarantined inbound email.
test.describe("activity", () => {
  test("a blocked run opens beside the list with its safety check, in plain words", async ({ buyer, buyerApi }) => {
    const blocked = await buyerApi.json<{ items: Run[] }>("GET", "/activity/runs?status=blocked");
    const quarantined = blocked.items.find((run) => run.reason?.startsWith("sender unverified"));
    const injection = blocked.items.find((run) => run.reason?.includes("instruction"));
    if (quarantined === undefined || injection === undefined) throw new Error("The seed's blocked runs are missing");

    await buyer.goto(`/activity?run=${quarantined.id}`);
    await expect(buyer.getByTestId(`run-row-${quarantined.id}`)).toHaveAttribute("data-status", "blocked");
    const detail = buyer.getByTestId("run-detail");
    await expect(detail.getByRole("heading", { name: "Identify a document" })).toBeVisible();
    await expect(detail).toContainText("Blocked by a safety check.");
    await expect(detail).toContainText("Unwrap an email");
    await expect(detail.getByRole("link", { name: "Review sender" })).toBeVisible();
    // Job and tool codes stay in the API; the screen reads words.
    await expect(buyer.getByRole("main")).not.toContainText(/classify_document|eml_unwrap|send_supplier_message/);

    // Another run opens in place, and the URL names it.
    await buyer.getByTestId(`run-row-${injection.id}`).getByRole("button").click();
    await expect(buyer).toHaveURL(new RegExp(`run=${injection.id}`));
    await expect(detail.getByRole("listitem").filter({ hasText: "Send to a supplier" })).toContainText("refused");

    await buyer.goto("/activity?run_status=blocked");
    const rows = buyer.getByTestId(/^run-row-/);
    await expect(rows.first()).toBeVisible();
    for (const row of await rows.all()) {
      await expect(row).toHaveAttribute("data-status", "blocked");
    }

    await buyer.goto("/activity?tab=tools");
    await expect(buyer.getByTestId("tool-row-create_po")).toContainText("never");
    await expect(buyer.getByTestId("tool-row-send_supplier_message")).toContainText("after approval");
    await expect(buyer.getByTestId("tool-row-pdf_parse")).toContainText(/Read a PDF\s*yes/);
  });

  test("audit deep link filters by record", async ({ buyer, buyerApi }) => {
    const negotiations = await buyerApi.json<{ items: Array<{ id: string }> }>("GET", "/negotiations");
    const id = negotiations.items[0]?.id;
    if (id === undefined) throw new Error("The seed has no negotiation");
    await buyer.goto(`/activity?tab=audit&entity_type=negotiation&entity_id=${id}`);
    await expect(buyer.getByRole("combobox", { name: /^Record/ })).toHaveValue("negotiation");
    await expect(buyer.getByLabel(/find a record/i)).toHaveValue(id);
    const rows = buyer.getByTestId(/^audit-row-/);
    await expect(rows.first().or(buyer.getByText("Nothing recorded for this record."))).toBeVisible();
    if ((await rows.count()) > 0) {
      // The code stays on the row for tests and exports; the cell reads words.
      await expect(rows.first()).toHaveAttribute("data-action", /^negotiation/);
    } else {
      await expect(buyer.getByText("Nothing recorded for this record.")).toBeVisible();
    }
  });
});
