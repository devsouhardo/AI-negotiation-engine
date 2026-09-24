import { useCallback, useReducer, useRef } from "react";
import type { ChangeEvent, ReactElement } from "react";

import { apiClient } from "@/lib/apiClient";
import {
  INITIAL_UPLOAD_STATE,
  type Document,
  type UploadEvent,
  type DocumentKind,
  type UploadMetadata,
  type UploadDocument,
  runUpload,
  uploadReducer,
} from "@/lib/upload";

export type UploadFileProps = {
  // `message` is set for a duplicate ("Already uploaded as ..."), which the caller must leave visible.
  onCreated: (document: Document, message?: string) => void;
  kind?: DocumentKind;
};

export function UploadFile({ kind, onCreated }: UploadFileProps): ReactElement {
  const [state, dispatch] = useReducer(uploadReducer, INITIAL_UPLOAD_STATE);
  const selectedFile = useRef<File | null>(null);

  const startUpload = useCallback(
    (file: File): void => {
      selectedFile.current = file;
      const emit = (event: UploadEvent): void => {
        dispatch(event);
        if (event.type === "created" && isDocument(event.document)) {
          onCreated(event.document, event.message);
        }
      };

      emit({ type: "select", file });
      if (file.size === 0) return;

      void runUpload(file, {
        ...(kind === undefined ? {} : { kind }),
        presign: async (metadata: UploadMetadata) => {
          const response = await apiClient.POST("/uploads", {
            body: metadata,
          });
          if (response.data === undefined) {
            throw new Error("No upload URL returned");
          }
          return response.data;
        },
        finalize: async (body) => {
          const response = await apiClient.POST("/documents", { body });
          if (response.data === undefined) {
            throw new Error("No document returned");
          }
          return { document: response.data, status: response.response.status };
        },
        onEvent: emit,
      }).catch(() => undefined);
    },
    [kind, onCreated],
  );

  const onChange = (event: ChangeEvent<HTMLInputElement>): void => {
    const file = event.currentTarget.files?.[0];
    event.currentTarget.value = "";
    if (file !== undefined) startUpload(file);
  };

  const retry = (): void => {
    const file = selectedFile.current;
    if (file === null || state.status !== "error" || !state.retryable) return;
    dispatch({ type: "retry" });
    startUpload(file);
  };

  const progressPercent =
    state.status === "uploading" && state.total > 0
      ? (state.loaded / state.total) * 100
      : 0;

  return (
    <section className="max-w-xl border border-line p-4">
      <label className="block text-xs font-semibold" htmlFor="upload-file">
        Upload file
      </label>
      <input
        id="upload-file"
        className="mt-3 block w-full text-xs"
        type="file"
        accept=".pdf,.csv,.xlsx,.xls,.eml,.msg,application/pdf,text/csv,message/rfc822"
        onChange={onChange}
      />

      {state.status === "presigning" && (
        <p className="mt-3 text-xs text-mut" role="status">
          Preparing upload
        </p>
      )}

      {state.status === "uploading" && (
        <div className="mt-3 text-xs" role="status">
          <p>
            {formatMegabytes(state.loaded)} of {formatMegabytes(state.total)} MB
          </p>
          <div
            className="mt-2 h-1 w-full bg-line"
            role="progressbar"
            aria-label="Upload progress"
            aria-valuemin={0}
            aria-valuemax={state.total}
            aria-valuenow={state.loaded}
          >
            <div
              className="h-1 bg-fg"
              style={{
                width: `${progressPercent.toString()}%`,
              }}
            />
          </div>
        </div>
      )}

      {state.status === "finalizing" && (
        <p className="mt-3 text-xs text-mut" role="status">
          Creating document
        </p>
      )}

      {state.status === "error" && (
        <div className="mt-3 text-xs">
          <p className="text-bad" role="alert">
            {state.message}
          </p>
          {state.retryable && (
            <button
              type="button"
              className="mt-2 border border-fg px-3 py-1 hover:bg-fg hover:text-bg"
              onClick={retry}
            >
              Retry
            </button>
          )}
        </div>
      )}

      {state.status === "done" && (
        <div className="mt-3 text-xs" role="status">
          {state.message !== undefined && <p>{state.message}</p>}
          <p>{state.document.filename ?? "Document created"}</p>
        </div>
      )}
    </section>
  );
}

function isDocument(document: UploadDocument): document is Document {
  return "tenant_id" in document && "storage_key" in document;
}

function formatMegabytes(bytes: number): string {
  return (bytes / (1024 * 1024)).toFixed(2).replace(/\.00$/, "");
}
