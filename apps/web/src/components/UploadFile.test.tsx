import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import type { ReactElement } from "react";
import { useState } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

const runUploadMock = vi.hoisted(() => vi.fn());

vi.mock("@/lib/upload", async () => {
  const actual = await vi.importActual<typeof import("@/lib/upload")>("@/lib/upload");
  return { ...actual, runUpload: runUploadMock };
});

import type { UploadDocument, UploadEvent } from "@/lib/upload";
import { UploadFile } from "./UploadFile";

const document: UploadDocument = {
  id: "11111111-1111-1111-1111-111111111111",
  tenant_id: "22222222-2222-2222-2222-222222222222",
  storage_key: "t/tenant/doc/quote.pdf",
  filename: "quote.pdf",
  display_name: "quote.pdf",
  mime: "application/pdf",
  size: 3,
  sha256: "a".repeat(64),
  source: "upload",
  supplier_id: null,
  kind: "quote",
  status: "received",
  parent_document_id: null,
  message_id: null,
  raw_deleted_at: null,
  meta: {},
  created_at: "2026-09-14T00:00:00Z",
  updated_at: "2026-09-14T00:00:00Z",
};

const pdf = (name = "quote.pdf"): File => new File(["x"], name, { type: "application/pdf" });
const choose = (...files: File[]): void => {
  fireEvent.change(screen.getByLabelText("Upload file"), { target: { files } });
};
type Deps = { kind?: string; supplierId?: string; onEvent?: (event: UploadEvent) => void };
const deps = (call: number): Deps => runUploadMock.mock.calls[call]?.[1] as Deps;

describe("UploadFile", () => {
  beforeEach(() => {
    runUploadMock.mockReset();
    runUploadMock.mockReturnValue(new Promise(() => undefined));
  });

  it("shows a real progress bar and calls onCreated with the batch size", async () => {
    let finish: (() => void) | undefined;
    runUploadMock.mockImplementation((_file: File, { onEvent }: Deps): Promise<UploadDocument> => {
      onEvent?.({ type: "presigned", uploadUrl: "https://storage.test/upload", storageKey: "k" });
      onEvent?.({ type: "progress", loaded: 1024 * 1024, total: 2 * 1024 * 1024 });
      return new Promise((resolve) => {
        finish = () => {
          onEvent?.({ type: "put_ok" });
          onEvent?.({ type: "created", document });
          resolve(document);
        };
      });
    });
    const onCreated = vi.fn();
    render(<UploadFile onCreated={onCreated} />);

    choose(new File([new Uint8Array(2 * 1024 * 1024)], "quote.pdf", { type: "application/pdf" }));

    expect(await screen.findByText("50%")).toBeInTheDocument();
    expect(screen.getByRole("progressbar", { name: "quote.pdf upload" })).toHaveAttribute("aria-valuenow", "1048576");
    finish?.();
    await waitFor(() => {
      expect(onCreated).toHaveBeenCalledWith(document, undefined, 1);
    });
    expect(screen.getByText("Uploaded")).toBeInTheDocument();
  });

  it("several files upload at once, one row each", () => {
    render(<UploadFile onCreated={vi.fn()} />);
    choose(pdf("a.pdf"), pdf("b.pdf"), pdf("c.pdf"));

    expect(runUploadMock).toHaveBeenCalledTimes(3);
    expect(screen.getAllByTestId("upload-item")).toHaveLength(3);
  });

  it("zero byte file shows Empty file without a request", () => {
    render(<UploadFile onCreated={vi.fn()} />);
    choose(new File([], "empty.pdf", { type: "application/pdf" }));

    expect(screen.getByRole("alert")).toHaveTextContent("Empty file");
    expect(runUploadMock).not.toHaveBeenCalled();
  });

  it("sends the chosen type with the upload", () => {
    render(<UploadFile onCreated={vi.fn()} />);
    fireEvent.click(screen.getByRole("radio", { name: /^Invoice/ }));
    expect(screen.getByText(/Invoice: a PDF is read line by line/)).toBeInTheDocument();

    choose(pdf());
    expect(deps(0).kind).toBe("invoice");
  });

  it("catches a file that does not fit the type before upload, and Not sure sends it", () => {
    render(<UploadFile onCreated={vi.fn()} />);
    fireEvent.click(screen.getByRole("radio", { name: /^Item list/ }));

    choose(pdf("catalog_2026.pdf"));
    expect(runUploadMock).not.toHaveBeenCalled();
    expect(screen.getByRole("alert")).toHaveTextContent("Item lists come in as CSV or XLSX.");

    fireEvent.click(screen.getByRole("button", { name: "Switch to Not sure" }));
    expect(runUploadMock).toHaveBeenCalledTimes(1);
    expect(deps(0).kind).toBeUndefined();
    expect(screen.getByRole("radio", { name: "Not sure" })).toBeChecked();
  });

  it("a new drop clears finished rows and keeps running ones", () => {
    render(<UploadFile onCreated={vi.fn()} />);
    choose(new File([], "empty.pdf", { type: "application/pdf" }));
    choose(pdf("next.pdf"));

    expect(screen.queryByText("empty.pdf")).toBeNull();
    expect(screen.getByText("next.pdf")).toBeInTheDocument();
  });

  it("an optional supplier is sent only when picked", () => {
    function Wrapper(): ReactElement {
      const [supplierId, setSupplierId] = useState<string | null>(null);
      return (
        <UploadFile
          onCreated={vi.fn()}
          supplier={{
            suppliers: [{ id: "s1", name: "Apex Packaging Co" }],
            supplierId,
            onSupplierChange: setSupplierId,
            optional: true,
          }}
        />
      );
    }
    render(<Wrapper />);
    expect(screen.getByLabelText("Upload file")).not.toBeDisabled();
    choose(pdf("a.pdf"));
    expect(deps(0).supplierId).toBeUndefined();

    fireEvent.change(screen.getByLabelText("Supplier"), { target: { value: "s1" } });
    choose(pdf("b.pdf"));
    expect(deps(1).supplierId).toBe("s1");
  });

  it("a fixed type hides the chips", () => {
    render(<UploadFile onCreated={vi.fn()} kind="contract" />);
    expect(screen.queryByRole("radio")).toBeNull();
    choose(new File(["x"], "terms.csv", { type: "text/csv" }));
    expect(screen.getByRole("alert")).toHaveTextContent(/^Contracts come in as PDF\.$/);
    expect(screen.queryByRole("button", { name: "Switch to Not sure" })).toBeNull();
  });

  it("a required supplier slot disables upload until chosen", () => {
    const onSupplierChange = vi.fn();
    render(
      <UploadFile
        onCreated={vi.fn()}
        kind="contract"
        supplier={{
          suppliers: [
            { id: "s1", name: "Apex Packaging Co" },
            { id: "s2", name: "Meridian Foods" },
          ],
          supplierId: null,
          onSupplierChange,
        }}
      />,
    );

    expect(screen.getByText("Meridian Foods")).toBeInTheDocument();
    expect(screen.getByLabelText("Upload file")).toBeDisabled();
    fireEvent.change(screen.getByLabelText("Supplier"), { target: { value: "s1" } });
    expect(onSupplierChange).toHaveBeenCalledWith("s1");
    choose(pdf("contract.pdf"));
    expect(runUploadMock).not.toHaveBeenCalled();
  });

  it("re-choosing the placeholder disables upload again", () => {
    function Wrapper(): ReactElement {
      const [supplierId, setSupplierId] = useState<string | null>(null);
      return (
        <UploadFile
          onCreated={vi.fn()}
          supplier={{
            suppliers: [{ id: "s1", name: "Apex Packaging Co" }],
            supplierId,
            onSupplierChange: setSupplierId,
          }}
        />
      );
    }
    render(<Wrapper />);

    const select = screen.getByLabelText("Supplier");
    fireEvent.change(select, { target: { value: "s1" } });
    expect(screen.getByLabelText("Upload file")).not.toBeDisabled();
    fireEvent.change(select, { target: { value: "" } });
    expect(screen.getByLabelText("Upload file")).toBeDisabled();
  });

  it("a chosen required supplier is sent with the contract", () => {
    render(
      <UploadFile
        onCreated={vi.fn()}
        kind="contract"
        supplier={{ suppliers: [{ id: "s1", name: "Apex Packaging Co" }], supplierId: "s1", onSupplierChange: vi.fn() }}
      />,
    );
    choose(pdf("contract.pdf"));

    expect(runUploadMock).toHaveBeenCalledTimes(1);
    expect(deps(0)).toMatchObject({ kind: "contract", supplierId: "s1" });
  });

  it("files dropped on the box upload too", () => {
    render(<UploadFile onCreated={vi.fn()} />);
    fireEvent.drop(screen.getByRole("region", { name: "Add documents" }), {
      dataTransfer: { files: [pdf("dropped.pdf")] },
    });

    expect(runUploadMock).toHaveBeenCalledTimes(1);
    expect(screen.getByText("dropped.pdf")).toBeInTheDocument();
  });
});
