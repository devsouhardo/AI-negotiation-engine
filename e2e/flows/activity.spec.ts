import { test, expect } from "../fixtures";

type Run = { id: string; kind: string; reason: string | null; block_code: string | null };

// Flow: runs, audit and what the AI may do (issues 273, 794, 796). The seed carries the mock's agent runs
// (apps/api/app/seed/harbor_fresh.py _AGENT_RUNS), including the quarantined inbound email.
test.describe("activity", () => {
  test("a blocked run opens beside the list with its safety check, in plain words", async ({ buyer, buyerApi }) => {
    const blocked = await buyerApi.json<{ items: Run[] }>("GET", "/activity/runs?status=blocked");
    const quarantined = blocked.items.find((run) => run.block_code === "sender_unverified");
    const injection = blocked.items.find((run) => run.block_code === "document_instruction");
    if (quarantined === undefined || injection === undefined) throw new Error("The seed's blocked runs are missing");

    await buyer.goto(`/activity?run=${quarantined.id}`);
    await expect(buyer.getByTestId(`run-row-${quarantined.id}`)).toHaveAttribute("data-status", "blocked");
    const detail = buyer.getByTestId("run-detail");
    await expect(detail.getByRole("heading", { name: "Identify a document" })).toBeVisible();
    await expect(detail).toContainText("Blocked by a safety check.");
    // Each step in the order it started, with how long it took; the model step has its tokens and cost.
    const steps = detail.getByRole("list", { name: "Steps" }).getByRole("listitem");
    await expect(steps.nth(0)).toContainText("Unwrap an email");
    await expect(steps.nth(0)).toContainText("0.2 s");
    await expect(steps.nth(1)).toContainText("Asked the AI to identify a document");
    await expect(steps.nth(1)).toContainText(/tokens in, .* out · .* USD/);
    await expect(steps.nth(2)).toContainText("Checked the sender");
    await expect(detail.getByRole("link", { name: "Review sender" })).toBeVisible();
    // What this job may use, from the registry in code.
    await expect(detail).toContainText("Unwrap an email, read a PDF, and identify a document.");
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

  test("audit finds a record by its name", async ({ buyer, buyerApi }) => {
    // Any record the log names (the seed's quarantined email document at least): search by the start of that name.
    const audit = await buyerApi.json<{ items: Array<{ entity_name: string | null }> }>("GET", "/activity/audit?limit=200");
    const name = audit.items.find((row) => row.entity_name !== null)?.entity_name?.slice(0, 5);
    if (name === undefined) throw new Error("The audit log names no record");

    await buyer.goto("/activity?tab=audit");
    await buyer.getByLabel(/find a record/i).fill(name);
    await expect(buyer).toHaveURL(/entity_name=/);
    const rows = buyer.getByTestId(/^audit-row-/);
    await expect(rows.first()).toBeVisible();
    for (const row of (await rows.all()).slice(0, 10)) {
      await expect(row).toContainText(name, { ignoreCase: true });
    }
  });
});
