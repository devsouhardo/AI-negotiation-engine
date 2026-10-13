import { describe, expect, it, vi } from "vitest";

import { ApiError } from "@/api/client";

import {
  INITIAL_UPLOAD_STATE,
  type Document,
  type UploadEvent,
  type UploadState,
  UNSUPPORTED_UPLOAD_MESSAGE,
  UPLOAD_ACCEPT,
  UploadPutError,
  runUpload,
  uploadReducer,
} from "./upload";

const file = new File(["quote"], "quote.pdf", { type: "application/pdf" });
const document: Document = {
  id: "11111111-1111-1111-1111-111111111111",
  tenant_id: "22222222-2222-2222-2222-222222222222",
  storage_key: "t/22222222-2222-2222-2222-222222222222/doc/quote.pdf",
  filename: "quote.pdf",
  display_name: "quote.pdf",
  supplier_match: null,
  columns_to_map: null,
  mime: "application/pdf",
  size: file.size,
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

function selected(): UploadState {
  return uploadReducer(INITIAL_UPLOAD_STATE, { type: "select", file });
}

function uploading(): UploadState {
  return uploadReducer(selected(), {
    type: "presigned",
    uploadUrl: "https://storage.test/upload",
    storageKey: "t/tenant/doc/quote.pdf",
  });
}

function apiError(
  status: number,
  type: string,
  detail?: string,
  extensions?: Readonly<Record<string, unknown>>,
): ApiError {
  return new ApiError(
    status,
    type,
    type,
    detail,
    undefined,
    undefined,
    extensions,
  );
}

describe("uploadReducer", () => {
  it("select moves idle to presigning", () => {
    expect(
      uploadReducer(INITIAL_UPLOAD_STATE, { type: "select", file }),
    ).toMatchObject({
      status: "presigning",
      file,
      attempt: 1,
    });
  });

  it("progress updates loaded and total", () => {
    const state = uploadReducer(uploading(), {
      type: "progress",
      loaded: 3,
      total: 7,
    });
    expect(state).toMatchObject({ status: "uploading", loaded: 3, total: 7 });
  });

  it("put_expired once re-presigns with attempt 2", () => {
    const state = uploadReducer(uploading(), { type: "put_expired" });
    expect(state).toMatchObject({ status: "presigning", file, attempt: 2 });
  });

  it("put_expired twice is a non retryable error", () => {
    const secondAttempt = uploadReducer(uploading(), { type: "put_expired" });
    const secondUpload = uploadReducer(secondAttempt, {
      type: "presigned",
      uploadUrl: "https://storage.test/upload-2",
      storageKey: "t/tenant/doc/quote.pdf",
    });
    const state = uploadReducer(secondUpload, { type: "put_expired" });
    expect(state).toMatchObject({
      status: "error",
      kind: "put_expired",
      message: "Upload link expired twice, try again",
      retryable: false,
    });
  });

  it("413 from presign formats max_size and is not retryable", () => {
    const state = uploadReducer(selected(), {
      type: "api_error",
      error: apiError(413, "file_too_large", undefined, {
        max_size: 50 * 1024 * 1024,
      }),
    });
    expect(state).toMatchObject({
      status: "error",
      kind: "file_too_large",
      message: "File is larger than 50 MB",
      retryable: false,
    });
  });

  it("409 duplicate_document is done with existing document", () => {
    const id = "33333333-3333-3333-3333-333333333333";
    const state = uploadReducer(
      { status: "finalizing", file, storageKey: "key", finalizeAttempt: 1 },
      {
        type: "api_error",
        error: apiError(409, "duplicate_document", undefined, {
          document_id: id,
        }),
      },
    );
    expect(state).toMatchObject({
      status: "done",
      message: "Already uploaded as an earlier document",
      document: { id },
    });
  });

  it("object_missing retries finalize once then errors", async () => {
    let state: UploadState = uploading();
    const dispatch = (event: UploadEvent): void => {
      state = uploadReducer(state, event);
    };
    const missing = apiError(404, "object_missing", "Object not found");
    const finalize = vi
      .fn()
      .mockRejectedValueOnce(missing)
      .mockRejectedValueOnce(missing);
    const sleep = vi.fn(async (): Promise<void> => {
      await Promise.resolve();
    });

    await expect(
      runUpload(
        file,
        {
          presign: vi.fn().mockResolvedValue({
            upload_url: "https://storage.test/upload",
            storage_key: "t/tenant/doc/quote.pdf",
          }),
          put: vi.fn().mockResolvedValue(undefined),
          finalize,
          sleep,
        },
        dispatch,
      ),
    ).rejects.toBe(missing);

    expect(finalize).toHaveBeenCalledTimes(2);
    expect(sleep).toHaveBeenCalledWith(1000);
    expect(state).toMatchObject({
      status: "error",
      kind: "object_missing",
      retryable: true,
    });
  });

  it("runUpload never calls fetch with the file body", async () => {
    const fetchSpy = vi.spyOn(globalThis, "fetch");
    const presign = vi.fn().mockResolvedValue({
      upload_url: "https://storage.test/upload",
      storage_key: "t/tenant/doc/quote.pdf",
    });
    const put = vi.fn().mockResolvedValue(undefined);
    const finalize = vi.fn().mockResolvedValue(document);

    await runUpload(file, { presign, put, finalize });

    expect(fetchSpy).not.toHaveBeenCalled();
    expect(presign).toHaveBeenCalledWith({
      filename: file.name,
      mime: file.type,
      size: file.size,
    });
    expect(finalize).toHaveBeenCalledWith({
      storage_key: "t/tenant/doc/quote.pdf",
      filename: file.name,
      source: "upload",
    });
    fetchSpy.mockRestore();
  });

  it("runUpload sends the preset document kind when provided", async () => {
    const finalize = vi.fn().mockResolvedValue(document);
    await runUpload(file, {
      kind: "contract",
      presign: vi.fn().mockResolvedValue({
        upload_url: "https://storage.test/upload",
        storage_key: "t/tenant/doc/contract.pdf",
      }),
      put: vi.fn().mockResolvedValue(undefined),
      finalize,
    });

    expect(finalize).toHaveBeenCalledWith({
      storage_key: "t/tenant/doc/contract.pdf",
      filename: file.name,
      source: "upload",
      kind: "contract",
    });
  });

  it("runUpload sends the chosen supplier_id when provided", async () => {
    const finalize = vi.fn().mockResolvedValue(document);
    await runUpload(file, {
      kind: "contract",
      supplierId: "33333333-3333-3333-3333-333333333333",
      presign: vi.fn().mockResolvedValue({
        upload_url: "https://storage.test/upload",
        storage_key: "t/tenant/doc/contract.pdf",
      }),
      put: vi.fn().mockResolvedValue(undefined),
      finalize,
    });

    expect(finalize).toHaveBeenCalledWith({
      storage_key: "t/tenant/doc/contract.pdf",
      filename: file.name,
      source: "upload",
      kind: "contract",
      supplier_id: "33333333-3333-3333-3333-333333333333",
    });
  });

  it("runUpload retries one expired storage URL", async () => {
    let state: UploadState = selected();
    const dispatch = (event: UploadEvent): void => {
      state = uploadReducer(state, event);
    };
    const presign = vi
      .fn()
      .mockResolvedValueOnce({
        upload_url: "https://storage.test/expired",
        storage_key: "t/tenant/doc/quote.pdf",
      })
      .mockResolvedValueOnce({
        upload_url: "https://storage.test/fresh",
        storage_key: "t/tenant/doc/quote.pdf",
      });
    const put = vi
      .fn()
      .mockRejectedValueOnce(new UploadPutError("expired", 403))
      .mockResolvedValueOnce(undefined);

    await runUpload(
      file,
      { presign, put, finalize: vi.fn().mockResolvedValue(document) },
      dispatch,
    );

    expect(presign).toHaveBeenCalledTimes(2);
    expect(put).toHaveBeenCalledTimes(2);
    expect(state).toMatchObject({ status: "done", document });
  });
});

describe("upload type allowlist (#607)", () => {
  it("accept matches the api allowlist exactly", () => {
    expect(UPLOAD_ACCEPT.split(",").sort()).toEqual(
      [
        ".pdf",
        ".csv",
        ".xlsx",
        ".xls",
        ".eml",
        "application/pdf",
        "text/csv",
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        "application/vnd.ms-excel",
        "message/rfc822",
      ].sort(),
    );
    expect(UPLOAD_ACCEPT).not.toContain(".msg");
  });

  it("a file with an empty type and unknown extension gets the readable message", async () => {
    const msg = new File(["x"], "mail.msg", { type: "" });
    const presign = vi.fn();
    const events: UploadEvent[] = [];
    await expect(
      runUpload(msg, { presign, finalize: vi.fn() }, (e) => events.push(e)),
    ).rejects.toBeInstanceOf(ApiError);
    expect(presign).not.toHaveBeenCalled();
    let state = uploadReducer(INITIAL_UPLOAD_STATE, { type: "select", file: msg });
    for (const event of events) state = uploadReducer(state, event);
    expect(state).toMatchObject({
      status: "error",
      kind: "unsupported_media_type",
      message: UNSUPPORTED_UPLOAD_MESSAGE,
    });
  });

  it("infers the type from the extension when the browser gives none", async () => {
    const eml = new File(["x"], "Quote.EML", { type: "" });
    const presign = vi.fn().mockRejectedValue(new Error("stop"));
    await expect(runUpload(eml, { presign, finalize: vi.fn() })).rejects.toThrow();
    expect(presign).toHaveBeenCalledWith(
      expect.objectContaining({ mime: "message/rfc822" }),
    );
  });

  it("a kind the file does not fit is a non retryable kind_mismatch", () => {
    const state = uploadReducer(
      { status: "finalizing", file, storageKey: "k", finalizeAttempt: 1 },
      { type: "api_error", error: apiError(422, "kind_mime_mismatch", "A quote cannot be uploaded as text/csv") },
    );
    expect(state).toMatchObject({ status: "error", kind: "kind_mismatch", retryable: false, file });
  });

  it("a blank 415 from the api still reads clearly", () => {
    const state = uploadReducer(selected(), {
      type: "api_error",
      error: apiError(415, "unsupported_media_type", "Unsupported upload media type: "),
    });
    expect(state).toMatchObject({ message: UNSUPPORTED_UPLOAD_MESSAGE });
  });
});
