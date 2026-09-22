import { test, expect } from "../fixtures";

test("seed shows the four mock figures and SE-77 realized", async ({
  buyer,
  buyerApi,
}) => {
  const events = await buyerApi.json<
    Array<{
      id: string;
      item_name: string;
      status: string;
      baseline_source: string;
      invoice_ids: string[];
    }>
  >("GET", "/savings/events");
  const realizedStretchFilm = events.find(
    (event) =>
      /stretch film/i.test(event.item_name) && event.status === "realized",
  );
  if (realizedStretchFilm === undefined) {
    throw new Error("Seeded SE-77 realized event was not found");
  }

  await buyer.goto("/savings");
  for (const amount of ["48,200", "31,400", "12,900", "6,150"]) {
    await expect(buyer.getByText(amount, { exact: true })).toBeVisible();
  }
  await expect(buyer.getByText(/total/i)).toHaveCount(0);

  const row = buyer.getByTestId(`savings-event-row-${realizedStretchFilm.id}`);
  await expect(row).toContainText("Stretch film");
  await expect(row).toContainText("Realized");
  await expect(row).toContainText(realizedStretchFilm.baseline_source);
  for (const invoiceId of realizedStretchFilm.invoice_ids) {
    await expect(row).toContainText(invoiceId);
  }
});
