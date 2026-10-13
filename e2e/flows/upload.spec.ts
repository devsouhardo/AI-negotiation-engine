import { readFileSync } from "node:fs";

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

  test("the detail opens the stored original through a short-lived link", async ({
    buyer,
  }) => {
    await buyer.goto("/documents/upload");
    const finalized = buyer.waitForResponse(
      (response) =>
        response.url().endsWith("/documents") &&
        response.request().method() === "POST" &&
        response.status() < 300,
    );
    // A rerun gets the same document back (200): the original is the same file either way.
    await buyer.getByLabel("Upload file").setInputFiles(fixturePath);
    const body = (await (await finalized).json()) as { id?: unknown };
    if (typeof body.id !== "string")
      throw new Error("Upload response has no document id");

    await buyer.goto(`/documents?selected=${body.id}`);
    // Headless Chromium has no PDF viewer, so the new tab downloads the file and keeps
    // about:blank: read the presigned storage request it makes instead.
    const storage = buyer
      .context()
      .waitForEvent("request", (request) => request.url().includes("X-Amz-Signature="));
    await buyer
      .getByTestId("document-detail")
      .getByRole("button", { name: "Open original" })
      .click();
    const original = await buyer.request.get((await storage).url());
    expect(original.status()).toBe(200);
    expect(await original.body()).toEqual(readFileSync(fixturePath));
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
