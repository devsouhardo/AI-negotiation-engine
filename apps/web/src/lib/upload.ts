import { ApiError, isApiError } from "@/api/client";
import type { components } from "@/api/types";

export type Document = components["schemas"]["DocumentRead"];
export type DocumentKind = components["schemas"]["DocumentKind"];

/** The smallest document shape available when the API reports a duplicate id. */
export type DuplicateDocument = {
  id: string;
  filename: string | null;
};

export type UploadDocument = Document | DuplicateDocument;

export type UploadMetadata = {
  filename: string;
  mime: string;
  size: number;
};

export type PresignedUpload = {
  upload_url: string;
  storage_key: string;
  expires_at?: string;
  max_size?: number;
};

export type FinalizeUpload = {
  storage_key: string;
  filename: string;
  source: "upload";
  kind?: DocumentKind;
  supplier_id?: string;
};

export type FinalizeResult =
  | UploadDocument
  | {
      document: UploadDocument;
      status: number;
    };

export const UPLOAD_MIME_BY_EXTENSION: Readonly<Record<string, string>> = {
  ".pdf": "application/pdf",
  ".csv": "text/csv",
  ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
  ".xls": "application/vnd.ms-excel",
  ".eml": "message/rfc822",
};

const ALLOWED_UPLOAD_MIMES = new Set(Object.values(UPLOAD_MIME_BY_EXTENSION));

export const UPLOAD_ACCEPT = [
  ...Object.keys(UPLOAD_MIME_BY_EXTENSION),
  ...ALLOWED_UPLOAD_MIMES,
].join(",");

export const UNSUPPORTED_UPLOAD_MESSAGE =
  "This file type is not supported. Upload PDF, CSV, XLSX or EML.";

// The screen replaces this with the reason for the chosen type (lib/documentPipeline.ts).
export const KIND_MISMATCH_MESSAGE = "This file does not fit the chosen type.";

export function uploadMime(file: File): string | null {
  if (ALLOWED_UPLOAD_MIMES.has(file.type)) return file.type;
  const dot = file.name.lastIndexOf(".");
  if (dot < 0) return null;
  return UPLOAD_MIME_BY_EXTENSION[file.name.slice(dot).toLowerCase()] ?? null;
}

export type UploadProgress = (loaded: number, total: number) => void;

export class UploadPutError extends Error {
  constructor(
    readonly kind: "expired" | "failed",
    readonly status?: number,
  ) {
    super(kind === "expired" ? "Upload link expired" : "Upload failed");
    this.name = "UploadPutError";
  }
}

export type UploadState =
  | { status: "idle" }
  | {
      status: "presigning";
      file: File;
      attempt: number;
    }
  | {
      status: "uploading";
      file: File;
      loaded: number;
      total: number;
      uploadUrl: string;
      storageKey: string;
      mime: string;
      attempt: number;
    }
  | {
      status: "finalizing";
      file: File;
      storageKey: string;
      finalizeAttempt: number;
    }
  | {
      status: "done";
      document: UploadDocument;
      message?: string;
    }
  | {
      status: "error";
      kind: UploadErrorKind;
      message: string;
      retryable: boolean;
      file?: File;
    };

export type UploadErrorKind =
  | "empty_file"
  | "file_too_large"
  | "unsupported_media_type"
  | "kind_mismatch"
  | "put_expired"
  | "put_failed"
  | "object_missing"
  | "api_error";

export type UploadEvent =
  | { type: "select"; file: File }
  | {
      type: "presigned";
      uploadUrl?: string;
      storageKey?: string;
      upload_url?: string;
      storage_key?: string;
      mime?: string;
    }
  | { type: "progress"; loaded: number; total: number }
  | { type: "put_ok" }
  | { type: "put_expired" }
  | { type: "put_failed"; message?: string; retryable?: boolean }
  | { type: "created"; document: UploadDocument; message?: string }
  | { type: "api_error"; error: ApiError }
  | { type: "retry" };

const initialState: UploadState = { status: "idle" };

export function uploadReducer(
  state: UploadState,
  event: UploadEvent,
): UploadState {
  switch (event.type) {
    case "select":
      if (event.file.size === 0) {
        return {
          status: "error",
          kind: "empty_file",
          message: "Empty file",
          retryable: false,
          file: event.file,
        };
      }
      return { status: "presigning", file: event.file, attempt: 1 };

    case "presigned":
      if (state.status !== "presigning") return state;
      {
        const uploadUrl = event.uploadUrl ?? event.upload_url;
        const storageKey = event.storageKey ?? event.storage_key;
        if (uploadUrl === undefined || storageKey === undefined) return state;
        return {
          status: "uploading",
          file: state.file,
          loaded: 0,
          total: state.file.size,
          uploadUrl,
          storageKey,
          mime: event.mime ?? state.file.type,
          attempt: state.attempt,
        };
      }

    case "progress":
      if (state.status !== "uploading") return state;
      return {
        ...state,
        loaded: event.loaded,
        total: event.total,
      };

    case "put_ok":
      if (state.status !== "uploading") return state;
      return {
        status: "finalizing",
        file: state.file,
        storageKey: state.storageKey,
        finalizeAttempt: 1,
      };

    case "put_expired":
      if (state.status !== "uploading") return state;
      if (state.attempt < 2) {
        return { status: "presigning", file: state.file, attempt: 2 };
      }
      return {
        status: "error",
        kind: "put_expired",
        message: "Upload link expired twice, try again",
        retryable: false,
        file: state.file,
      };

    case "put_failed":
      if (state.status !== "uploading") return state;
      return {
        status: "error",
        kind: "put_failed",
        message: event.message ?? "Upload failed",
        retryable: event.retryable ?? true,
        file: state.file,
      };

    case "created":
      return {
        status: "done",
        document: event.document,
        ...(event.message === undefined ? {} : { message: event.message }),
      };

    case "api_error":
      return reduceApiError(state, event.error);

    case "retry":
      if (state.status !== "error" || state.file === undefined) return state;
      return { status: "presigning", file: state.file, attempt: 1 };
  }
}

function reduceApiError(state: UploadState, error: ApiError): UploadState {
  const duplicateId = duplicateDocumentId(error);
  if (error.status === 409 && error.type === "duplicate_document") {
    const duplicate = duplicateDocument(error, duplicateId);
    return {
      status: "done",
      document: duplicate,
      message: duplicateMessage(duplicate),
    };
  }

  if (isObjectMissing(error) && state.status === "finalizing") {
    if (state.finalizeAttempt < 2) {
      return { ...state, finalizeAttempt: 2 };
    }
    return {
      status: "error",
      kind: "object_missing",
      message: "The uploaded object could not be found",
      retryable: true,
      file: state.file,
    };
  }

  if (error.status === 413) {
    const maxSize = problemNumber(error, "max_size");
    const file = stateFile(state);
    return {
      status: "error",
      kind: "file_too_large",
      message:
        maxSize === undefined
          ? (error.detail ?? "File is larger than the allowed limit")
          : `File is larger than ${formatMegabytes(maxSize)}`,
      retryable: false,
      ...(file === undefined ? {} : { file }),
    };
  }

  if (error.status === 415 || error.type === "unsupported_media_type") {
    const file = stateFile(state);
    return {
      status: "error",
      kind: "unsupported_media_type",
      message: UNSUPPORTED_UPLOAD_MESSAGE,
      retryable: false,
      ...(file === undefined ? {} : { file }),
    };
  }

  if (error.type === "kind_mime_mismatch") {
    const file = stateFile(state);
    return {
      status: "error",
      kind: "kind_mismatch",
      message: KIND_MISMATCH_MESSAGE,
      retryable: false,
      ...(file === undefined ? {} : { file }),
    };
  }

  const file = stateFile(state);
  return {
    status: "error",
    kind: "api_error",
    message: error.detail ?? error.title,
    retryable: error.status === 0 || error.status >= 500,
    ...(file === undefined ? {} : { file }),
  };
}

function stateFile(state: UploadState): File | undefined {
  return state.status === "idle" || state.status === "done"
    ? undefined
    : state.file;
}

function isObjectMissing(error: ApiError): boolean {
  return (
    (error.status === 404 && error.type === "object_missing") ||
    (error.status === 409 && error.type === "upload_incomplete")
  );
}

function readRecord(value: unknown): Record<string, unknown> | undefined {
  return typeof value === "object" && value !== null
    ? (value as Record<string, unknown>)
    : undefined;
}

function problemValue(error: ApiError, key: string): unknown {
  const errorRecord = readRecord(error);
  const direct = errorRecord?.[key];
  if (direct !== undefined) return direct;
  const extensions = readRecord(errorRecord?.extensions);
  return extensions?.[key];
}

function problemNumber(error: ApiError, key: string): number | undefined {
  const value = problemValue(error, key);
  return typeof value === "number" && Number.isFinite(value)
    ? value
    : undefined;
}

function duplicateDocumentId(error: ApiError): string | undefined {
  const direct = problemValue(error, "document_id");
  if (typeof direct === "string" && direct.length > 0) return direct;
  const detail = error.detail ?? "";
  const match = detail.match(/[0-9a-f]{8}-[0-9a-f-]{27,}/i);
  return match?.[0];
}

// A duplicate names the existing document, never its id (#621).
function duplicateMessage(document: { filename: string | null }): string {
  return `Already uploaded as ${document.filename ?? "an earlier document"}`;
}

function duplicateDocument(
  error: ApiError,
  id: string | undefined,
): UploadDocument {
  const existing = readRecord(problemValue(error, "document"));
  if (isDocumentRecord(existing)) return existing;
  const existingId = existing?.id;
  return {
    id:
      typeof existingId === "string" ? existingId : (id ?? "existing document"),
    filename: typeof existing?.filename === "string" ? existing.filename : null,
  };
}

function isDocumentRecord(value: unknown): value is Document {
  const record = readRecord(value);
  return (
    record !== undefined &&
    typeof record.id === "string" &&
    typeof record.tenant_id === "string" &&
    typeof record.storage_key === "string" &&
    typeof record.sha256 === "string"
  );
}

function formatMegabytes(bytes: number): string {
  const megabytes = bytes / (1024 * 1024);
  const formatted = megabytes.toFixed(2).replace(/\.00$/, "");
  return `${formatted} MB`;
}

export type UploadDependencies = {
  kind?: DocumentKind;
  supplierId?: string;
  presign: (metadata: UploadMetadata) => Promise<PresignedUpload>;
  put?: (
    uploadUrl: string,
    file: File,
    mime: string,
    onProgress: UploadProgress,
  ) => Promise<void>;
  finalize: (body: FinalizeUpload) => Promise<FinalizeResult>;
  sleep?: (milliseconds: number) => Promise<void>;
  onEvent?: (event: UploadEvent) => void;
  dispatch?: (event: UploadEvent) => void;
};

export async function runUpload(
  file: File,
  deps: UploadDependencies,
  onEvent?: (event: UploadEvent) => void,
): Promise<UploadDocument> {
  const emit = onEvent ?? deps.onEvent ?? deps.dispatch ?? (() => {});
  const put = deps.put ?? putToStorage;
  const sleep = deps.sleep ?? delay;
  const mime = uploadMime(file);
  if (mime === null) {
    const error = new ApiError(
      415,
      "unsupported_media_type",
      "Unsupported media type",
      UNSUPPORTED_UPLOAD_MESSAGE,
      undefined,
      undefined,
    );
    emit({ type: "api_error", error });
    throw error;
  }
  let uploadAttempt = 1;
  for (; uploadAttempt <= 2; uploadAttempt += 1) {
    let presigned: PresignedUpload;
    try {
      presigned = await deps.presign({
        filename: file.name,
        mime,
        size: file.size,
      });
      emit({
        type: "presigned",
        uploadUrl: presigned.upload_url,
        storageKey: presigned.storage_key,
        mime,
      });
    } catch (error) {
      const apiError = toApiError(error);
      emit({ type: "api_error", error: apiError });
      throw error;
    }

    try {
      await put(presigned.upload_url, file, mime, (loaded, total) => {
        emit({ type: "progress", loaded, total });
      });
      emit({ type: "put_ok" });
    } catch (error) {
      if (isExpiredPut(error)) {
        emit({ type: "put_expired" });
        if (uploadAttempt === 1) continue;
        throw error;
      }
      emit({
        type: "put_failed",
        message: errorMessage(error, "Upload failed"),
      });
      throw error;
    }

    let finalizeAttempt = 1;
    while (finalizeAttempt <= 2) {
      try {
        const result = await deps.finalize({
          storage_key: presigned.storage_key,
          filename: file.name,
          source: "upload",
          ...(deps.kind === undefined ? {} : { kind: deps.kind }),
          ...(deps.supplierId === undefined ? {} : { supplier_id: deps.supplierId }),
        });
        const normalized = normalizeFinalizeResult(result);
        if (normalized.status === 200) {
          emit({
            type: "created",
            document: normalized.document,
            message: duplicateMessage(normalized.document),
          });
        } else {
          emit({ type: "created", document: normalized.document });
        }
        return normalized.document;
      } catch (error) {
        const apiError = toApiError(error);
        if (isObjectMissing(apiError) && finalizeAttempt === 1) {
          emit({ type: "api_error", error: apiError });
          finalizeAttempt = 2;
          await sleep(1000);
          continue;
        }
        if (apiError.type === "duplicate_document") {
          emit({ type: "api_error", error: apiError });
          const duplicate = duplicateDocument(
            apiError,
            duplicateDocumentId(apiError),
          );
          emit({
            type: "created",
            document: duplicate,
            message: duplicateMessage(duplicate),
          });
          return duplicate;
        }
        emit({ type: "api_error", error: apiError });
        throw error;
      }
    }
  }

  throw new Error("Upload did not complete");
}

function normalizeFinalizeResult(result: FinalizeResult): {
  document: UploadDocument;
  status: number;
} {
  if (isFinalizeEnvelope(result)) return result;
  return { document: result, status: 201 };
}

function isFinalizeEnvelope(
  result: FinalizeResult,
): result is { document: UploadDocument; status: number } {
  return (
    typeof result === "object" &&
    "document" in result &&
    "status" in result &&
    typeof result.status === "number"
  );
}

function isExpiredPut(error: unknown): boolean {
  if (error instanceof UploadPutError) return error.kind === "expired";
  const record = readRecord(error);
  return record?.kind === "expired" || record?.status === 403;
}

function errorMessage(error: unknown, fallback: string): string {
  if (error instanceof Error && error.message.length > 0) return error.message;
  return fallback;
}

function toApiError(error: unknown): ApiError {
  if (isApiError(error)) return error;
  return new ApiError(
    0,
    "network_error",
    "Network error",
    errorMessage(error, "The request could not be completed"),
    undefined,
    undefined,
  );
}

function delay(milliseconds: number): Promise<void> {
  return new Promise((resolve) => {
    globalThis.setTimeout(resolve, milliseconds);
  });
}

function putToStorage(
  uploadUrl: string,
  file: File,
  mime: string,
  onProgress: UploadProgress,
): Promise<void> {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("PUT", uploadUrl);
    xhr.setRequestHeader("Content-Type", mime);
    xhr.upload.onprogress = (event) => {
      onProgress(
        event.loaded,
        event.lengthComputable ? event.total : file.size,
      );
    };
    xhr.onload = () => {
      if (xhr.status === 200 || xhr.status === 204) {
        resolve();
      } else if (xhr.status === 403) {
        reject(new UploadPutError("expired", xhr.status));
      } else {
        reject(new UploadPutError("failed", xhr.status));
      }
    };
    xhr.onerror = () => {
      reject(new UploadPutError("failed", xhr.status));
    };
    xhr.onabort = () => {
      reject(new UploadPutError("failed", xhr.status));
    };
    xhr.send(file);
  });
}

export { initialState, initialState as INITIAL_UPLOAD_STATE };
