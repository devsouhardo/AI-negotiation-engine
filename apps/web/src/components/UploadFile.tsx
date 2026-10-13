import { Link } from "@tanstack/react-router";
import { useId, useRef, useState } from "react";
import type { DragEvent, ReactElement } from "react";

import { buttonClass } from "@/components/ui/button";
import { ProgressBar, StatusDot, type Tone } from "@/components/ui/status";
import { apiClient } from "@/lib/apiClient";
import { UPLOAD_KINDS, fitsKind, kindMismatchMessage, uploadChoice, type UploadKind } from "@/lib/documentPipeline";
import {
  type Document,
  type UploadDocument,
  type UploadEvent,
  type UploadMetadata,
  type UploadState,
  UPLOAD_ACCEPT,
  runUpload,
  uploadReducer,
} from "@/lib/upload";

export type SupplierOption = { id: string; name: string };

export type UploadFileProps = {
  /**
   * Called once per created document. `message` is set for a duplicate ("Already uploaded as ..."),
   * which stays visible; `batch` is how many files were dropped together.
   */
  onCreated: (document: Document, message: string | undefined, batch: number) => void;
  /** A fixed type, e.g. the contracts page: no type chips. */
  kind?: UploadKind;
  /**
   * Supplier slot. Required by default: upload waits until one is chosen. `optional` makes it
   * a "match from file" picker that is sent only when set.
   */
  supplier?: {
    suppliers: SupplierOption[];
    supplierId: string | null;
    onSupplierChange: (supplierId: string) => void;
    optional?: boolean;
  };
};

type Item = { id: number; file: File; kind: UploadKind | undefined; state: UploadState };

const RUNNING: ReadonlySet<UploadState["status"]> = new Set(["presigning", "uploading", "finalizing"]);

/**
 * The dashed drop box: drag and drop or browse, several files at once, each with its own
 * bar. A file that does not fit the chosen type is caught here, before any upload.
 */
export function UploadFile({ kind: fixedKind, onCreated, supplier }: UploadFileProps): ReactElement {
  const [items, setItems] = useState<Item[]>([]);
  const [chosen, setChosen] = useState<UploadKind | undefined>(undefined);
  const [dragging, setDragging] = useState(false);
  const input = useRef<HTMLInputElement>(null);
  const nextId = useRef(0);
  const radioName = useId();
  const kind = fixedKind ?? chosen;
  const blocked = supplier !== undefined && supplier.optional !== true && !supplier.supplierId;

  function upload(item: Item, batch: number): void {
    const emit = (event: UploadEvent): void => {
      setItems((current) =>
        current.map((entry) => (entry.id === item.id ? { ...entry, state: uploadReducer(entry.state, event) } : entry)),
      );
      if (event.type === "created" && isDocument(event.document)) onCreated(event.document, event.message, batch);
    };
    emit({ type: "select", file: item.file });
    if (item.file.size === 0) return;
    void runUpload(item.file, {
      ...(item.kind === undefined ? {} : { kind: item.kind }),
      ...(supplier?.supplierId ? { supplierId: supplier.supplierId } : {}),
      presign: async (metadata: UploadMetadata) => {
        const response = await apiClient.POST("/uploads", { body: metadata });
        if (response.data === undefined) throw new Error("No upload URL returned");
        return response.data;
      },
      finalize: async (body) => {
        const response = await apiClient.POST("/documents", { body });
        if (response.data === undefined) throw new Error("No document returned");
        return { document: response.data, status: response.response.status };
      },
      onEvent: emit,
    }).catch(() => undefined);
  }

  function add(files: readonly File[]): void {
    if (blocked || files.length === 0) return;
    const fresh = files.map((file): Item => {
      nextId.current += 1;
      const fits = kind === undefined || fitsKind(file, kind);
      return {
        id: nextId.current,
        file,
        kind,
        state: fits
          ? { status: "idle" }
          : { status: "error", kind: "kind_mismatch", message: "", retryable: false, file },
      };
    });
    // A new drop replaces finished and failed rows; uploads still running stay.
    setItems((current) => [...current.filter((item) => RUNNING.has(item.state.status)), ...fresh]);
    for (const item of fresh) if (item.state.status === "idle") upload(item, files.length);
  }

  function switchToNotSure(): void {
    setChosen(undefined);
    const switched = items
      .filter((item) => item.state.status === "error" && item.state.kind === "kind_mismatch")
      .map((item) => ({ ...item, kind: undefined }));
    setItems((current) => current.map((item) => switched.find((entry) => entry.id === item.id) ?? item));
    for (const item of switched) upload(item, switched.length);
  }

  function onDrop(event: DragEvent<HTMLElement>): void {
    event.preventDefault();
    setDragging(false);
    add(Array.from(event.dataTransfer.files));
  }

  const supplierSelect =
    supplier === undefined ? null : supplier.optional === true ? (
      <select
        aria-label="Supplier"
        className="rounded-[7px] border border-dashed border-[#3a3a3a] bg-bg px-2 py-1 text-mut"
        value={supplier.supplierId ?? ""}
        onChange={(event) => {
          supplier.onSupplierChange(event.target.value);
        }}
      >
        <option value="">Supplier: match from file</option>
        {supplier.suppliers.map((option) => (
          <option key={option.id} value={option.id}>
            {option.name}
          </option>
        ))}
      </select>
    ) : (
      <div>
        <label className="block font-semibold" htmlFor="upload-supplier">
          Supplier
        </label>
        <select
          id="upload-supplier"
          aria-label="Supplier"
          className="mt-1 block w-full max-w-xs rounded-md border border-line bg-bg px-2 py-1 text-fg"
          value={supplier.supplierId ?? ""}
          onChange={(event) => {
            supplier.onSupplierChange(event.target.value);
          }}
        >
          <option value="">Choose supplier</option>
          {supplier.suppliers.map((option) => (
            <option key={option.id} value={option.id}>
              {option.name}
            </option>
          ))}
        </select>
        {blocked ? <p className="mt-1 text-mut">Choose a supplier before uploading.</p> : null}
      </div>
    );

  return (
    <section
      aria-label="Add documents"
      className={`rounded-[10px] border border-dashed p-4 text-xs transition-colors duration-150 ${dragging ? "border-fg bg-sur" : "border-[#3a3a3a]"}`}
      onDragOver={(event) => {
        event.preventDefault();
        setDragging(true);
      }}
      onDragLeave={(event) => {
        if (!event.currentTarget.contains(event.relatedTarget instanceof Node ? event.relatedTarget : null))
          setDragging(false);
      }}
      onDrop={onDrop}
    >
      <div className={fixedKind === undefined ? "grid gap-4 md:grid-cols-[260px_1fr] md:gap-6" : "grid gap-3"}>
        {fixedKind === undefined ? null : supplierSelect}
        <div>
          <p className="text-[13px]">
            <b className="font-semibold">Drop files here</b> or{" "}
            <button
              type="button"
              disabled={blocked}
              className="underline underline-offset-2 hover:text-mut disabled:cursor-not-allowed disabled:opacity-40"
              onClick={() => input.current?.click()}
            >
              browse<span className="sr-only"> to upload documents</span>
            </button>
          </p>
          <p className="mt-1 text-dim">
            {fixedKind === undefined
              ? "PDF, CSV, XLSX, EML. Up to 50 MB each. Several at once."
              : `${uploadChoice(fixedKind).formats.replaceAll(" · ", ", ")}. Up to 50 MB each.`}
          </p>
          <input
            ref={input}
            id="upload-file"
            type="file"
            multiple
            tabIndex={-1}
            aria-label="Upload file"
            className="sr-only"
            accept={UPLOAD_ACCEPT}
            disabled={blocked}
            onChange={(event) => {
              const files = Array.from(event.currentTarget.files ?? []);
              event.currentTarget.value = "";
              add(files);
            }}
          />
        </div>

        {fixedKind === undefined ? (
          <div>
            <fieldset>
              <legend className="mb-1.5 text-[11px] text-mut">What are you adding?</legend>
              <div className="flex flex-wrap gap-1.5">
                {[...UPLOAD_KINDS, undefined].map((option) => {
                  const choice = uploadChoice(option);
                  return (
                    <label
                      key={choice.label}
                      className="inline-flex cursor-pointer items-center gap-1.5 rounded-[7px] border border-[#333] px-2.5 py-1 text-mut transition-colors duration-150 hover:text-fg has-checked:border-fg has-checked:bg-[#141414] has-checked:text-fg has-focus-visible:outline-1 has-focus-visible:outline-fg"
                    >
                      <input
                        type="radio"
                        name={radioName}
                        className="sr-only"
                        checked={chosen === option}
                        onChange={() => {
                          setChosen(option);
                        }}
                      />
                      {choice.label}
                      {choice.formats === "" ? null : (
                        <small className="font-mono text-[10px] text-dim">{choice.formats}</small>
                      )}
                    </label>
                  );
                })}
                {supplierSelect}
              </div>
            </fieldset>
            <p className="mt-2 text-[11.5px] text-mut">{uploadChoice(chosen).hint}</p>
          </div>
        ) : null}
      </div>

      {items.length > 0 ? (
        <ul aria-label="Uploads" className="mt-3 border-t border-line">
          {items.map((item) => (
            <UploadRow
              key={item.id}
              item={item}
              canSwitch={fixedKind === undefined}
              onRetry={() => {
                upload(item, 1);
              }}
              onSwitch={switchToNotSure}
              onRemove={() => {
                setItems((current) => current.filter((entry) => entry.id !== item.id));
              }}
            />
          ))}
        </ul>
      ) : null}
    </section>
  );
}

function rowLabel(state: UploadState): { tone: Tone; text: string } {
  switch (state.status) {
    case "idle":
    case "presigning":
      return { tone: "idle", text: "Preparing" };
    case "uploading":
      return {
        tone: "work",
        text: `${Math.round(state.total > 0 ? (state.loaded / state.total) * 100 : 0).toString()}%`,
      };
    case "finalizing":
      return { tone: "work", text: "Creating" };
    case "done":
      return { tone: "ok", text: "Uploaded" };
    case "error":
      return { tone: "bad", text: "Not uploaded" };
  }
}

function UploadRow({
  item,
  canSwitch,
  onRetry,
  onSwitch,
  onRemove,
}: {
  item: Item;
  canSwitch: boolean;
  onRetry: () => void;
  onSwitch: () => void;
  onRemove: () => void;
}): ReactElement {
  const { file, state } = item;
  const label = rowLabel(state);
  const mismatch = state.status === "error" && state.kind === "kind_mismatch";
  return (
    <li
      data-testid="upload-item"
      className="grid animate-rise grid-cols-[minmax(0,1fr)_auto] items-center gap-x-3 border-b border-line/60 py-2"
    >
      <span className="truncate">{file.name}</span>
      <StatusDot tone={label.tone}>{label.text}</StatusDot>
      {state.status === "uploading" ? (
        <ProgressBar
          value={state.loaded}
          max={state.total}
          label={`${file.name} upload`}
          className="col-span-2 mt-1.5 w-full"
        />
      ) : null}
      {state.status === "done" && state.message !== undefined ? (
        <Link
          className="col-span-2 mt-1 text-mut underline underline-offset-2"
          to="/documents"
          search={{ highlight: state.document.id }}
        >
          {state.message}
        </Link>
      ) : null}
      {state.status === "error" ? (
        <div className="col-span-2 mt-1.5 border-l-2 border-bad bg-[#0e0606] px-3 py-2">
          <p role="alert" className="text-mut">
            {mismatch && item.kind !== undefined ? kindMismatchMessage(file, item.kind, canSwitch) : state.message}
          </p>
          <div className="mt-2 flex flex-wrap gap-2">
            {state.retryable ? (
              <button type="button" className={buttonClass("secondary", "sm")} onClick={onRetry}>
                Retry
              </button>
            ) : null}
            {mismatch && canSwitch ? (
              <button type="button" className={buttonClass("secondary", "sm")} onClick={onSwitch}>
                Switch to Not sure
              </button>
            ) : null}
            <button type="button" className={buttonClass("ghost", "sm")} onClick={onRemove}>
              Remove
            </button>
          </div>
        </div>
      ) : null}
    </li>
  );
}

function isDocument(document: UploadDocument): document is Document {
  return "tenant_id" in document && "storage_key" in document;
}
