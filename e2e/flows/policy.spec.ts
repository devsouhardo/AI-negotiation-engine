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
    await expect(admin.getByText("5% of quoted price")).toBeVisible();
    const impact = admin.getByTestId(`draft-impact-${negotiation.id}`);
    // The mock rounds this ask to 6.8%; the seed's reference price puts it at 6.8x%.
    await expect(impact).toContainText(/the 6\.8\d?% ask/);
    await expect(impact).toContainText("The ask exceeds the max price concession.");

    // Nothing was saved: the stored limit is still 12.
    const stored = await buyerApi.json<{ max_concession_pct: string }>("GET", "/policy");
    expect(Number(stored.max_concession_pct)).toBe(12);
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
    await expect(buyer.getByText(/only an admin can change policy/i)).toBeVisible();
    await expect(buyer.getByRole("button", { name: /save/i })).toHaveCount(0);
    await expect(buyer.getByLabel(/max price concession ask/i)).toBeDisabled();
  });
});
