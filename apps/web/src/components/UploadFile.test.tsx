import { fireEvent, render, screen, waitFor } from "@testing-library/react";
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
});
