import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import type { ReactElement } from "react";
import { useState } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

const runUploadMock = vi.hoisted(() => vi.fn());

vi.mock("@/lib/upload", async () => {
  const actual =
    await vi.importActual<typeof import("@/lib/upload")>("@/lib/upload");
  return { ...actual, runUpload: runUploadMock };
});

import type { UploadDocument, UploadEvent } from "@/lib/upload";
import { UploadFile } from "./UploadFile";

const document: UploadDocument = {
  id: "11111111-1111-1111-1111-111111111111",
  tenant_id: "22222222-2222-2222-2222-222222222222",
  storage_key: "t/tenant/doc/quote.pdf",
  filename: "quote.pdf",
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

describe("UploadFile", () => {
  beforeEach(() => {
    runUploadMock.mockReset();
  });

  it("renders progress text and calls onCreated", async () => {
    let finishUpload: (() => void) | undefined;
    runUploadMock.mockImplementation(
      (
        _file: File,
        deps: { onEvent?: (event: UploadEvent) => void },
      ): Promise<UploadDocument> => {
        deps.onEvent?.({
          type: "presigned",
          uploadUrl: "https://storage.test/upload",
          storageKey: "t/tenant/doc/quote.pdf",
        });
        deps.onEvent?.({
          type: "progress",
          loaded: 1024 * 1024,
          total: 2 * 1024 * 1024,
        });
        return new Promise((resolve) => {
          finishUpload = () => {
            deps.onEvent?.({ type: "put_ok" });
            deps.onEvent?.({ type: "created", document });
            resolve(document);
          };
        });
      },
    );
    const onCreated = vi.fn();
    render(<UploadFile onCreated={onCreated} />);

    const file = new File([new Uint8Array(2 * 1024 * 1024)], "quote.pdf", {
      type: "application/pdf",
    });
    fireEvent.change(screen.getByLabelText("Upload file"), {
      target: { files: [file] },
    });

    expect(await screen.findByText("1 of 2 MB")).toBeInTheDocument();
    finishUpload?.();
    await waitFor(() => {
      expect(onCreated).toHaveBeenCalledWith(document, undefined);
    });
    expect(screen.getByText("quote.pdf")).toBeInTheDocument();
  });

  it("zero byte file shows Empty file without a request", () => {
    const onCreated = vi.fn();
    render(<UploadFile onCreated={onCreated} />);

    fireEvent.change(screen.getByLabelText("Upload file"), {
      target: {
        files: [new File([], "empty.pdf", { type: "application/pdf" })],
      },
    });

    expect(screen.getByRole("alert")).toHaveTextContent("Empty file");
    expect(runUploadMock).not.toHaveBeenCalled();
  });

  it("no supplier slot when the prop is omitted", () => {
    render(<UploadFile onCreated={vi.fn()} />);

    expect(screen.queryByLabelText("Supplier")).not.toBeInTheDocument();
    expect(screen.getByLabelText("Upload file")).not.toBeDisabled();
  });

  it("supplier slot renders options and disables upload until chosen", () => {
    const onSupplierChange = vi.fn();
    render(
      <UploadFile
        onCreated={vi.fn()}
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

    const select = screen.getByLabelText("Supplier");
    expect(select).toBeInTheDocument();
    expect(screen.getByText("Apex Packaging Co")).toBeInTheDocument();
    expect(screen.getByText("Meridian Foods")).toBeInTheDocument();
    expect(screen.getByLabelText("Upload file")).toBeDisabled();

    fireEvent.change(select, { target: { value: "s1" } });
    expect(onSupplierChange).toHaveBeenCalledWith("s1");

    fireEvent.change(screen.getByLabelText("Upload file"), {
      target: {
        files: [new File(["x"], "contract.pdf", { type: "application/pdf" })],
      },
    });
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

    fireEvent.change(screen.getByLabelText("Upload file"), {
      target: {
        files: [new File(["x"], "contract.pdf", { type: "application/pdf" })],
      },
    });
    expect(runUploadMock).not.toHaveBeenCalled();
  });

  it("upload proceeds and sends supplier_id once a supplier is chosen", () => {
    runUploadMock.mockResolvedValue(document);
    render(
      <UploadFile
        onCreated={vi.fn()}
        kind="contract"
        supplier={{
          suppliers: [{ id: "s1", name: "Apex Packaging Co" }],
          supplierId: "s1",
          onSupplierChange: vi.fn(),
        }}
      />,
    );

    expect(screen.getByLabelText("Upload file")).not.toBeDisabled();
    fireEvent.change(screen.getByLabelText("Upload file"), {
      target: {
        files: [new File(["x"], "contract.pdf", { type: "application/pdf" })],
      },
    });

    expect(runUploadMock).toHaveBeenCalledTimes(1);
    const deps = runUploadMock.mock.calls[0]?.[1] as { supplierId?: string };
    expect(deps.supplierId).toBe("s1");
  });
});
