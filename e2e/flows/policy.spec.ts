import { test, expect } from "../fixtures";

// Flow: limits and autonomy (issue 263). The mock's 6.8% ask is Meridian's (0.455 against a 0.488
// reference), not the seeded Bluepeak one, so the first test opens it from the Meridian opportunity
// through the real API before lowering the limit.
type Opportunity = { id: string; supplier: { name: string }; status: string };
type Negotiation = { id: string; supplier_name: string | null; state: string };

async function openMeridianAsk(api: { json: <T>(m: string, p: string, b?: unknown) => Promise<T> }): Promise<Negotiation> {
  const negotiations = await api.json<{ items: Negotiation[] }>("GET", "/negotiations");
  const open = negotiations.items.find(
    (row) => /Meridian/i.test(row.supplier_name ?? "") && ["TARGET_SET", "ASK_DRAFTED", "WAITING_APPROVAL"].includes(row.state),
  );
  if (open !== undefined) return open;
  const opportunities = await api.json<{ items: Opportunity[] }>("GET", "/opportunities?status=open");
  const meridian = opportunities.items.find((row) => /Meridian/i.test(row.supplier.name));
  if (meridian === undefined) throw new Error("No open Meridian opportunity in the seed");
  const created = await api.json<Negotiation>("POST", `/opportunities/${meridian.id}/negotiate`);
  return api.json<Negotiation>("POST", `/negotiations/${created.id}/target`, { target_price: "0.455", walk_away_price: "0.475" });
}

test.describe("policy", () => {
  test("lowering max concession to 5 shows the seeded draft failing the policy check", async ({ admin, buyerApi }) => {
    const negotiation = await openMeridianAsk(buyerApi);

    await admin.goto("/policy");
    const slider = admin.getByLabel(/max price concession ask/i);
    await expect(slider).toHaveValue("12");
    await expect(admin.getByTestId(`draft-impact-${negotiation.id}`)).toContainText("passes");

    // A range input cannot be filled; set it the way a drag would and let React see the input event.
    await slider.evaluate((element, value) => {
      const input = element as HTMLInputElement;
      const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")?.set;
      setter?.call(input, value);
      input.dispatchEvent(new Event("input", { bubbles: true }));
    }, "5");
    // The unsaved change is named at the top and the limit says what it was (#793).
    await expect(admin.getByTestId("policy-limit-max_concession_pct")).toContainText("5% was 12%");
    await expect(admin.getByText("1 change not saved")).toBeVisible();
    const impact = admin.getByTestId(`draft-impact-${negotiation.id}`);
    // The mock rounds this ask to 6.8%; the seed's reference price puts it at 6.8x%.
    await expect(impact).toContainText(/6\.8\d?% ask/);
    await expect(impact).toContainText("would fail: above the 5% limit");

    // Nothing was saved: the stored limit is still 12, and Discard puts the form back.
    const stored = await buyerApi.json<{ max_concession_pct: string }>("GET", "/policy");
    expect(Number(stored.max_concession_pct)).toBe(12);
    await admin.getByRole("button", { name: "Discard" }).click();
    await expect(slider).toHaveValue("12");
    await expect(admin.getByText(/not saved/)).toHaveCount(0);
    await expect(impact).toContainText("passes");
  });

  test("choosing a level is an unsaved change until Save, and nothing is sent before", async ({ admin, adminApi }) => {
    await admin.goto("/policy");
    const two = admin.getByRole("button", { name: /^Level 2:/ });
    await two.click();
    await expect(two).toHaveAttribute("aria-pressed", "true");
    await expect(admin.getByText("1 change not saved")).toBeVisible();
    expect((await adminApi.json<{ autonomy_level: number }>("GET", "/policy")).autonomy_level).toBe(1);
    await admin.getByRole("button", { name: "Discard" }).click();
    await expect(admin.getByRole("button", { name: /^Level 1:/ })).toHaveAttribute("aria-pressed", "true");
  });

  test("level 3 is disabled without the gates flag", async ({ admin }) => {
    await admin.goto("/policy");
    const three = admin.getByRole("button", { name: /^Level 3:/ });
    await expect(three).toBeDisabled();
    await expect(three).toHaveAttribute("title", "Locked until the production gates pass.");
    await expect(admin.getByRole("button", { name: /^Level 4:/ })).toBeDisabled();
    await expect(admin.getByRole("button", { name: /^Level 1:/ })).toHaveAttribute("aria-pressed", "true");
  });

  test("buyer sees policy read-only", async ({ buyer }) => {
    await buyer.goto("/policy");
    await expect(buyer.getByText("Only an admin can change policy. You can see every limit.")).toBeVisible();
    await expect(buyer.getByRole("button", { name: /save/i })).toHaveCount(0);
    await expect(buyer.getByLabel(/max price concession ask/i)).toBeDisabled();
    await expect(buyer.getByRole("switch", { name: /low risk approved by policy/i })).toBeDisabled();
  });
});
