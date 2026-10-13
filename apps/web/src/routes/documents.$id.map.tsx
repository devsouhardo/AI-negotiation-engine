import { useEffect, useMemo, useState } from "react";
import type { ReactElement, ReactNode, SyntheticEvent } from "react";
import { createFileRoute, Link, useNavigate } from "@tanstack/react-router";
import { useQuery, useQueryClient } from "@tanstack/react-query";

import type { components } from "@/api/types";
import { isApiError, isNotFoundError } from "@/api/client";
import { ColumnMapper, USE_DEFAULT } from "@/components/mapping/ColumnMapper";
import {
  TEMPLATE_LABELS,
  candidateColumns,
  matchByName,
  orderFields,
  startBlocker,
  templateFromUpload,
  warningText,
  type Template,
} from "@/components/mapping/fields";
import { SamplePreview } from "@/components/mapping/SamplePreview";
import {
  TaxConventionChoice,
  type TaxConvention,
} from "@/components/mapping/TaxConventionChoice";
import { NotFoundState } from "@/components/NotFoundState";
import { buttonClass } from "@/components/ui/button";
import { ErrorState, Skeleton, SkeletonRows } from "@/components/ui/states";
import { apiClient } from "@/lib/apiClient";
import { isAdmin, useRole } from "@/lib/auth";
import { formatNumber } from "@/lib/format";
import {
  clearMappingDraft,
  readMappingDraft,
  writeMappingDraft,
} from "@/lib/mappingDraft";

export const Route = createFileRoute("/documents/$id/map")({
  component: MappingPage,
});

type Schemas = components["schemas"];
type ImportMapping = Schemas["ImportMappingRead"];
type ImportMappingCreate = Schemas["ImportMappingCreate"];
type MappingValidation = Schemas["MappingValidation"];
type DocumentColumns = Schemas["DocumentColumnsRead"];
type DocumentDetail = Schemas["DocumentDetail"];

const TEMPLATES: readonly Template[] = ["po", "invoice", "item_master"];

export function MappingPage(): ReactElement {
  const { id } = Route.useParams();
  return <MappingScreen documentId={id} />;
}

export type MappingScreenProps = {
  documentId: string;
};

/** Loads the file's columns and the document, then hands both to the form. */
export function MappingScreen({
  documentId,
}: MappingScreenProps): ReactElement {
  useEffect(() => {
    document.title = "Map columns · APRON";
  }, []);

  const columnsQuery = useQuery({
    queryKey: ["document-columns", documentId],
    queryFn: async (): Promise<DocumentColumns> => {
      const response = await apiClient.GET("/documents/{document_id}/columns", {
        params: { path: { document_id: documentId } },
      });
      if (response.data === undefined)
        throw new Error("No detected columns returned");
      return response.data;
    },
  });
  const documentQuery = useQuery({
    queryKey: ["document", documentId],
    queryFn: async (): Promise<DocumentDetail> => {
      const response = await apiClient.GET("/documents/{document_id}", {
        params: { path: { document_id: documentId } },
      });
      if (response.data === undefined) throw new Error("No document returned");
      return response.data;
    },
  });

  if (columnsQuery.data !== undefined && documentQuery.data !== undefined) {
    return (
      <MappingForm
        key={documentId}
        documentId={documentId}
        columns={columnsQuery.data}
        document={documentQuery.data}
      />
    );
  }

  const error = columnsQuery.error ?? documentQuery.error;
  if (error === null) return <MappingSkeleton />;
  if (isNotFoundError(error)) {
    return (
      <NotFoundState
        noun="document"
        backHref="/documents"
        backLabel="Back to documents"
      />
    );
  }
  const notTabular = isApiError(error) && error.status === 415;
  return (
    <div className="max-w-6xl">
      <PageHeading filename={documentQuery.data?.display_name ?? null} />
      {notTabular ? (
        <ErrorState message="This file is not a spreadsheet, so there are no columns to map." />
      ) : (
        <ErrorState
          message="The file's columns could not be loaded. Your mapping so far is kept."
          onRetry={() => {
            void columnsQuery.refetch();
            void documentQuery.refetch();
          }}
        />
      )}
    </div>
  );
}

function PageHeading({
  filename,
  children,
}: {
  filename: string | null;
  children?: ReactNode;
}): ReactElement {
  return (
    <div>
      <nav aria-label="Breadcrumb" className="text-[11px] text-dim">
        <Link to="/documents" className="hover:text-fg">
          Documents
        </Link>
        {filename === null ? null : (
          <>
            {" · "}
            <span aria-current="page" className="break-all">
              {filename}
            </span>
          </>
        )}
      </nav>
      <h1 className="mt-1 text-lg font-semibold">Map columns</h1>
      {children}
    </div>
  );
}

function MappingSkeleton(): ReactElement {
  return (
    <div className="max-w-6xl">
      <Skeleton className="h-2.5 w-48" />
      <Skeleton className="mt-3 h-4 w-32" />
      <Skeleton className="mt-2 h-2.5 w-80 max-w-full" />
      <div className="mt-2 grid gap-5 lg:grid-cols-2">
        <SkeletonRows rows={8} columns={3} label="Loading the file's columns" />
        <Skeleton className="mt-4 h-36 w-full" />
      </div>
    </div>
  );
}

type MappingFormProps = {
  documentId: string;
  columns: DocumentColumns;
  document: DocumentDetail;
};

function MappingForm({
  documentId,
  columns: { columns, sample, row_count: rowCount },
  document,
}: MappingFormProps): ReactElement {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  // Only admins may save a mapping (POST /import-mappings); a buyer imports with a saved one.
  const canSaveMapping = isAdmin(useRole());
  const chosenTemplate = templateFromUpload(document);
  const [restored] = useState(() => readMappingDraft(documentId));
  const [template, setTemplate] = useState<Template>(
    chosenTemplate ?? restored?.template ?? "po",
  );
  // null until the person changes a column: the fields then show their name matches.
  const [edits, setEdits] = useState<Record<string, string> | null>(
    restored?.columnMap ?? null,
  );
  const [currencyDefault, setCurrencyDefault] = useState<string | null>(
    restored?.currencyDefault ?? null,
  );
  const [taxConvention, setTaxConvention] = useState<TaxConvention | null>(
    restored?.taxConvention ?? null,
  );
  const [mappingName, setMappingName] = useState(
    restored?.mappingName ?? templateName(template),
  );
  const [selectedMappingId, setSelectedMappingId] = useState("");
  const [startError, setStartError] = useState<string | null>(null);
  const [isStarting, setIsStarting] = useState(false);

  // A template's fields never change, so one check with no columns lists them once.
  const targetsQuery = useQuery({
    queryKey: ["import-targets", template],
    staleTime: Infinity,
    queryFn: async (): Promise<MappingValidation["targets"]> => {
      const response = await apiClient.POST("/import-mappings/validate", {
        params: { query: { document_id: documentId } },
        body: { template, column_map: {}, tax_convention: "exclusive" },
      });
      if (response.data === undefined)
        throw new Error("No template fields returned");
      return response.data.targets;
    },
  });
  const targets = targetsQuery.data;

  const columnMap = useMemo(
    () => edits ?? matchByName(columns, targets ?? []),
    [edits, columns, targets],
  );
  const mapSignature = JSON.stringify(
    Object.entries(columnMap).sort(([left], [right]) =>
      left.localeCompare(right),
    ),
  );

  const validationQuery = useQuery({
    queryKey: [
      "mapping-validation",
      documentId,
      template,
      taxConvention ?? "exclusive",
      currencyDefault,
      mapSignature,
    ],
    enabled: targets !== undefined,
    // Keep the last answer on screen while the next pick is checked, within one template.
    placeholderData: (previous, previousQuery) =>
      previousQuery?.queryKey[2] === template ? previous : undefined,
    queryFn: async (): Promise<MappingValidation> => {
      const response = await apiClient.POST("/import-mappings/validate", {
        params: { query: { document_id: documentId } },
        body: {
          template,
          column_map: columnMap,
          tax_convention: taxConvention ?? "exclusive",
          currency_default: currencyDefault,
        },
      });
      if (response.data === undefined)
        throw new Error("No mapping validation returned");
      return response.data;
    },
  });

  const mappingsQuery = useQuery({
    queryKey: ["import-mappings"],
    queryFn: async (): Promise<ImportMapping[]> => {
      const response = await apiClient.GET("/import-mappings", {});
      if (response.data === undefined)
        throw new Error("No saved mappings returned");
      return response.data;
    },
  });

  // Same key and shape as useTenantTimezone, so one fetch serves both.
  const displayQuery = useQuery({
    queryKey: ["settings-display"],
    queryFn: async () => {
      const { data } = await apiClient.GET("/settings/display");
      if (!data) throw new Error("No display settings returned");
      return data;
    },
    staleTime: 5 * 60 * 1000,
  });

  useEffect(() => {
    writeMappingDraft(documentId, {
      template,
      columnMap: edits,
      currencyDefault,
      taxConvention,
      mappingName,
    });
  }, [
    documentId,
    template,
    edits,
    currencyDefault,
    taxConvention,
    mappingName,
  ]);

  const validation = validationQuery.data;
  const filled = useMemo(
    () =>
      new Set([
        ...Object.keys(columnMap),
        ...(currencyDefault === null ? [] : ["currency"]),
      ]),
    [columnMap, currencyDefault],
  );
  const rows = useMemo(
    () =>
      orderFields(targets ?? [], validation?.missing_required ?? [], filled),
    [targets, validation?.missing_required, filled],
  );
  const labels = useMemo(
    () =>
      Object.fromEntries(
        (targets ?? []).map((target) => [target.key, target.label]),
      ),
    [targets],
  );
  const candidates = useMemo(
    () =>
      new Map(
        rows
          .filter((row) => row.state === "missing")
          .map((row) => [row.key, candidateColumns(row, columns, columnMap)]),
      ),
    [rows, columns, columnMap],
  );
  const fieldsByColumn = useMemo(() => {
    const byColumn = new Map<string, string[]>();
    for (const [key, column] of Object.entries(columnMap)) {
      byColumn.set(column, [
        ...(byColumn.get(column) ?? []),
        labels[key] ?? key,
      ]);
    }
    return byColumn;
  }, [columnMap, labels]);
  const invalidTargets = useMemo(
    () =>
      new Set(
        validation?.conflicts.flatMap((conflict) => conflict.targets) ?? [],
      ),
    [validation?.conflicts],
  );

  const matchingSavedMappings = useMemo(
    () =>
      (mappingsQuery.data ?? []).filter(
        (mapping) =>
          mapping.template === template &&
          Object.values(mapping.column_map).every((source) =>
            columns.includes(source),
          ),
      ),
    [columns, mappingsQuery.data, template],
  );
  const selectedSavedMapping = matchingSavedMappings.find(
    (mapping) => mapping.id === selectedMappingId,
  );
  const usesSavedMappingAsIs =
    selectedSavedMapping !== undefined &&
    selectedSavedMapping.tax_convention === taxConvention &&
    selectedSavedMapping.currency_default === currencyDefault &&
    mapsEqual(selectedSavedMapping.column_map, columnMap);
  const buyerWithoutMapping =
    !canSaveMapping &&
    mappingsQuery.isSuccess &&
    matchingSavedMappings.length === 0;

  const blocker = validationQuery.isError
    ? "The mapping could not be checked."
    : !canSaveMapping && selectedSavedMapping === undefined
      ? "Pick a saved mapping above to start. Only an admin can save a new one."
      : validation === undefined
        ? "Checking the mapping."
        : (startBlocker(validation, filled, labels, taxConvention !== null) ??
          (!canSaveMapping && !usesSavedMappingAsIs
            ? "Only an admin can change a saved mapping."
            : canSaveMapping && mappingName.trim() === ""
              ? "Name the mapping to start."
              : null));
  const canStart =
    blocker === null &&
    validation?.ok === true &&
    !validationQuery.isPlaceholderData &&
    !isStarting;

  const pick = (target: string, value: string): void => {
    const rest = Object.fromEntries(
      Object.entries(columnMap).filter(([key]) => key !== target),
    );
    if (target === "currency") {
      setCurrencyDefault(
        value === USE_DEFAULT
          ? (currencyDefault ?? displayQuery.data?.base_currency ?? null)
          : null,
      );
    }
    setEdits(
      value === "" || value === USE_DEFAULT
        ? rest
        : { ...rest, [target]: value },
    );
    setStartError(null);
  };

  const changeTemplate = (next: Template): void => {
    setTemplate(next);
    setEdits(null);
    setCurrencyDefault(null);
    setTaxConvention(null);
    setSelectedMappingId("");
    setMappingName(templateName(next));
    setStartError(null);
  };

  const applySavedMapping = (mappingId: string): void => {
    setSelectedMappingId(mappingId);
    setStartError(null);
    const mapping = matchingSavedMappings.find(
      (candidate) => candidate.id === mappingId,
    );
    if (mapping === undefined) {
      setEdits(null);
      setCurrencyDefault(null);
      return;
    }
    setEdits({ ...mapping.column_map });
    setCurrencyDefault(mapping.currency_default);
    setMappingName(mapping.name);
    // Prices import only once a person confirms the tax convention for this file.
    setTaxConvention(null);
  };

  const createOrReuseMapping = async (
    tax: TaxConvention,
  ): Promise<ImportMapping> => {
    if (selectedSavedMapping !== undefined && usesSavedMappingAsIs)
      return selectedSavedMapping;
    const body: ImportMappingCreate = {
      name: mappingName.trim(),
      template,
      column_map: columnMap,
      tax_convention: tax,
      currency_default: currencyDefault,
    };
    try {
      const response = await apiClient.POST("/import-mappings", { body });
      if (response.data === undefined)
        throw new Error("No saved mapping returned");
      return response.data;
    } catch (error) {
      if (
        !isApiError(error) ||
        error.status !== 409 ||
        error.type !== "duplicate_name"
      ) {
        throw error;
      }
      const response = await apiClient.GET("/import-mappings", {});
      const existing = response.data?.find(
        (mapping) =>
          mapping.name === body.name && mapping.template === body.template,
      );
      if (
        existing === undefined ||
        existing.tax_convention !== body.tax_convention ||
        existing.currency_default !== body.currency_default ||
        !mapsEqual(existing.column_map, body.column_map)
      ) {
        throw new Error(
          `A mapping named ${body.name} already exists. Choose a different name.`,
        );
      }
      return existing;
    }
  };

  const handleStart = async (
    event: SyntheticEvent<HTMLFormElement>,
  ): Promise<void> => {
    event.preventDefault();
    if (taxConvention === null || !canStart) return;
    setStartError(null);
    setIsStarting(true);
    try {
      const mapping = await createOrReuseMapping(taxConvention);
      const response = await apiClient.POST("/imports", {
        body: { document_id: documentId, mapping_id: mapping.id },
      });
      if (response.data === undefined)
        throw new Error("No import run returned");
      clearMappingDraft(documentId);
      void queryClient.invalidateQueries({ queryKey: ["imports"] });
      void queryClient.invalidateQueries({ queryKey: ["documents"] });
      await navigate({ to: "/documents", search: { highlight: documentId } });
    } catch (error) {
      setStartError(
        isApiError(error) && error.type === "import_already_running"
          ? "This file is already importing with this mapping."
          : error instanceof Error
            ? error.message
            : "The import could not start. Try again.",
      );
    } finally {
      setIsStarting(false);
    }
  };

  const baseCurrency = displayQuery.data?.base_currency;
  const matched = new Set(Object.values(columnMap)).size;
  // Every data row in the file, counted by the API the way the import will read them.
  const fileRows = `${formatNumber(String(rowCount))} rows`;

  return (
    <form className="max-w-6xl" onSubmit={(event) => void handleStart(event)}>
      <div className="flex flex-wrap items-end justify-between gap-3">
        <PageHeading filename={document.display_name ?? document.filename}>
          <p className="mt-1 flex flex-wrap items-center gap-x-1.5 text-xs text-mut">
            {chosenTemplate === null ? (
              <select
                aria-label="Template"
                value={template}
                onChange={(event) => {
                  const next = TEMPLATES.find(
                    (option) => option === event.currentTarget.value,
                  );
                  if (next !== undefined) changeTemplate(next);
                }}
                className="rounded-md border border-line bg-bg px-2 py-0.5 text-xs text-fg"
              >
                {TEMPLATES.map((option) => (
                  <option key={option} value={option}>
                    {TEMPLATE_LABELS[option]}
                  </option>
                ))}
              </select>
            ) : (
              <span>
                {TEMPLATE_LABELS[template]}, from your choice at upload
              </span>
            )}
            <span>· {fileRows}</span>
            <span>· {formatNumber(String(columns.length))} columns</span>
            <span>· {formatNumber(String(matched))} matched</span>
          </p>
        </PageHeading>
        {matchingSavedMappings.length > 0 ? (
          <select
            aria-label="Saved mapping"
            value={selectedMappingId}
            onChange={(event) => {
              applySavedMapping(event.currentTarget.value);
            }}
            className="max-w-full rounded-md border border-line bg-bg px-2.5 py-1 text-xs text-fg"
          >
            <option value="">Use a saved mapping</option>
            {matchingSavedMappings.map((mapping) => (
              <option key={mapping.id} value={mapping.id}>
                {mapping.name}
              </option>
            ))}
          </select>
        ) : null}
      </div>

      {buyerWithoutMapping ? (
        <p role="alert" className="mt-3 text-xs text-mut">
          An admin must save a mapping for this file type. Ask an admin to map
          this file once; you can then import with that mapping.
        </p>
      ) : null}
      {mappingsQuery.isError ? (
        <ErrorState
          message="Saved mappings could not be loaded."
          onRetry={() => void mappingsQuery.refetch()}
        />
      ) : null}

      <div className="mt-4 grid items-start gap-5 lg:grid-cols-2">
        <section aria-label="Fields" className="min-w-0">
          {targets !== undefined ? (
            <ColumnMapper
              rows={rows}
              columns={columns}
              columnMap={columnMap}
              sample={sample}
              candidates={candidates}
              currencyDefault={currencyDefault}
              baseCurrency={baseCurrency}
              invalidTargets={invalidTargets}
              readOnly={!canSaveMapping}
              onPick={pick}
            />
          ) : targetsQuery.isError ? (
            <ErrorState
              message="The template's fields could not be loaded. Your mapping so far is kept."
              onRetry={() => void targetsQuery.refetch()}
            />
          ) : (
            <SkeletonRows
              rows={8}
              columns={3}
              label="Loading fields"
            />
          )}
          {selectedSavedMapping !== undefined ? (
            <p className="mt-2 text-xs text-mut">
              Suggested mapping shown. Start import confirms it for this file.
            </p>
          ) : null}
        </section>

        <div className="min-w-0 space-y-3">
          <SamplePreview
            columns={columns}
            sample={sample}
            fieldsByColumn={fieldsByColumn}
            pickColumns={new Set([...candidates.values()].flat())}
          />
          <TaxConventionChoice
            value={taxConvention}
            disabled={buyerWithoutMapping}
            onChange={(next) => {
              setTaxConvention(next);
              setStartError(null);
            }}
          />
          {validation?.warnings.map((warning) => (
            <p key={warning} className="text-xs text-mut">
              {warningText(warning)}
            </p>
          ))}
        </div>
      </div>

      {buyerWithoutMapping ? null : (
        <div className="mt-5 flex flex-wrap items-center justify-between gap-3 border-t border-line pt-4">
          {canSaveMapping ? (
            <label className="flex flex-wrap items-center gap-2 text-xs text-mut">
              Saved for next time as
              <input
                type="text"
                aria-label="Mapping name"
                value={mappingName}
                onChange={(event) => {
                  setMappingName(event.currentTarget.value);
                }}
                className="w-56 max-w-full rounded-md border border-line bg-bg px-2 py-1 text-xs text-fg"
              />
            </label>
          ) : (
            <span />
          )}
          <div className="flex flex-wrap items-center justify-end gap-3">
            {blocker === null ? null : (
              <p className="text-xs text-dim">{blocker}</p>
            )}
            {validationQuery.isError ? (
              <button
                type="button"
                className={buttonClass("secondary")}
                onClick={() => void validationQuery.refetch()}
              >
                Check again
              </button>
            ) : null}
            <button
              type="submit"
              disabled={!canStart}
              className={buttonClass("primary")}
            >
              {isStarting ? "Starting import" : `Start import · ${fileRows}`}
            </button>
          </div>
        </div>
      )}
      {startError === null ? null : (
        <ErrorState message={`${startError} Your mapping is kept.`} />
      )}
    </form>
  );
}

function templateName(template: Template): string {
  return `${TEMPLATE_LABELS[template]} mapping`;
}

function mapsEqual(
  left: Readonly<Record<string, string>>,
  right: Readonly<Record<string, string>>,
): boolean {
  const leftKeys = Object.keys(left);
  return (
    leftKeys.length === Object.keys(right).length &&
    leftKeys.every((key) => left[key] === right[key])
  );
}
