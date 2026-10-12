import { test, expect } from "../fixtures";

const fixturePath = new URL("./fixtures/quote.pdf", import.meta.url).pathname;

test.describe("document upload", () => {
  test("upload fixture pdf and see document created", async ({
    buyer,
    buyerApi,
  }) => {
    await buyer.goto("/documents/upload");
    const finalized = buyer.waitForResponse(
      (response) =>
        response.url().endsWith("/documents") &&
        response.request().method() === "POST" &&
        (response.status() === 200 || response.status() === 201),
    );
    await buyer.getByLabel("Upload file").setInputFiles(fixturePath);

    const response = await finalized;
    const body = (await response.json()) as { id?: unknown };
    if (typeof body.id !== "string")
      throw new Error("Upload response has no document id");
    const stored = await buyerApi.json<{ id: string }>(
      "GET",
      `/documents/${body.id}`,
    );
    expect(stored.id).toBe(body.id);
    await expect(buyer.getByText("quote.pdf", { exact: true })).toBeVisible();
  });

  test("uploading the same file again shows Already uploaded", async ({
    buyer,
  }) => {
    await buyer.goto("/documents/upload");
    await buyer.getByLabel("Upload file").setInputFiles(fixturePath);
    await expect(buyer.getByText("quote.pdf", { exact: true })).toBeVisible();

    await buyer.getByLabel("Upload file").setInputFiles(fixturePath);
    await expect(buyer.getByText(/Already uploaded as/).last()).toBeVisible();
  });
});
