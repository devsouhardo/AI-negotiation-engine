import { useEffect, useMemo, useState } from "react";
import type { ReactElement, SyntheticEvent } from "react";
import { createFileRoute, useNavigate } from "@tanstack/react-router";
import { useQuery } from "@tanstack/react-query";

import type { components } from "@/api/types";
import { isApiError, isNotFoundError } from "@/api/client";
import { ColumnMapper } from "@/components/mapping/ColumnMapper";
import { NotFoundState } from "@/components/NotFoundState";
import { SamplePreview } from "@/components/mapping/SamplePreview";
import {
  TaxConventionChoice,
  type TaxConvention,
} from "@/components/mapping/TaxConventionChoice";
import { apiClient } from "@/lib/apiClient";
import { isAdmin, useRole } from "@/lib/auth";
import {
  clearMappingDraft,
  readMappingDraft,
  writeMappingDraft,
} from "@/lib/mappingDraft";

export const Route = createFileRoute("/documents/$id/map")({
  component: MappingPage,
});

type Template = components["schemas"]["Template"];
type ImportMapping = components["schemas"]["ImportMappingRead"];
type ImportMappingCreate = components["schemas"]["ImportMappingCreate"];
type MappingValidation = components["schemas"]["MappingValidation"];
type DocumentColumns = components["schemas"]["DocumentColumnsRead"];

const TEMPLATES: ReadonlyArray<{ value: Template; label: string }> = [
  { value: "po", label: "Purchase order (po)" },
  { value: "invoice", label: "Invoice" },
  { value: "item_master", label: "Item master" },
];

export function MappingPage(): ReactElement {
  const { id } = Route.useParams();
  return <MappingScreen documentId={id} />;
}

export type MappingScreenProps = {
  documentId: string;
};

export function MappingScreen({
  documentId,
}: MappingScreenProps): ReactElement {
  const navigate = useNavigate();
  const role = useRole();
  // Only admins may save a mapping (POST /import-mappings); a buyer imports with a saved one.
  const canSaveMapping = isAdmin(role);
  const restoredDraft = readMappingDraft(documentId);
  const [template, setTemplate] = useState<Template>(
    restoredDraft?.template ?? "po",
  );
  const [columnMap, setColumnMap] = useState<Record<string, string>>(
    restoredDraft?.columnMap ?? {},
  );
  const [taxConvention, setTaxConvention] = useState<TaxConvention | null>(
    restoredDraft?.taxConvention ?? null,
  );
  const [selectedMappingId, setSelectedMappingId] = useState("");
  const [mappingName, setMappingName] = useState(
    restoredDraft?.mappingName ?? "Purchase order mapping",
  );
  const [suggested, setSuggested] = useState(false);
  const [templateRequiredTargets, setTemplateRequiredTargets] = useState<
    ReadonlyArray<string>
  >([]);
  const [startError, setStartError] = useState<string | null>(null);
  const [isStarting, setIsStarting] = useState(false);

  const columnsQuery = useQuery({
    queryKey: ["document-columns", documentId],
    queryFn: async (): Promise<DocumentColumns> => {
      const response = await apiClient.GET("/documents/{document_id}/columns", {
        params: { path: { document_id: documentId } },
      });
      if (response.data === undefined) {
        throw new Error("No detected columns returned");
      }
      return response.data;
    },
  });

  const mappingsQuery = useQuery({
    queryKey: ["import-mappings"],
    queryFn: async (): Promise<ImportMapping[]> => {
      const response = await apiClient.GET("/import-mappings", {});
      if (response.data === undefined) {
        throw new Error("No saved mappings returned");
      }
      return response.data;
    },
  });

  const mapSignature = useMemo(
    () =>
      Object.entries(columnMap)
        .sort(([left], [right]) => left.localeCompare(right))
        .map(([target, source]) => `${target}=${source}`)
        .join("&"),
    [columnMap],
  );
  const effectiveTaxConvention: TaxConvention = taxConvention ?? "exclusive";

  const validationQuery = useQuery({
    queryKey: [
      "mapping-validation",
      documentId,
      template,
      effectiveTaxConvention,
      mapSignature,
    ],
    enabled: columnsQuery.data !== undefined,
    queryFn: async (): Promise<MappingValidation> => {
      const response = await apiClient.POST("/import-mappings/validate", {
        params: { query: { document_id: documentId } },
        body: {
          template,
          column_map: columnMap,
          tax_convention: effectiveTaxConvention,
        },
      });
      if (response.data === undefined) {
        throw new Error("No mapping validation returned");
      }
      return response.data;
    },
  });

  useEffect(() => {
    document.title = "Map document · APRON";
  }, []);

  useEffect(() => {
    writeMappingDraft(documentId, {
      template,
      columnMap,
      taxConvention,
      mappingName,
    });
  }, [documentId, template, columnMap, taxConvention, mappingName]);

  useEffect(() => {
    if (validationQuery.data === undefined) return;
    const nextRequiredTargets = validationQuery.data.missing_required;
    const timer = window.setTimeout(() => {
      setTemplateRequiredTargets((previous) =>
        Array.from(new Set([...previous, ...nextRequiredTargets])),
      );
    }, 0);
    return () => {
      window.clearTimeout(timer);
    };
  }, [mapSignature, template, validationQuery.data]);

  const columns = useMemo(
    () => columnsQuery.data?.columns ?? [],
    [columnsQuery.data],
  );
  const sample = columnsQuery.data?.sample ?? [];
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

  const validation = validationQuery.data;
  const requiredTargets = useMemo(
    () =>
      new Set([
        ...templateRequiredTargets,
        ...(validation?.missing_required ?? []),
      ]),
    [templateRequiredTargets, validation?.missing_required],
  );
  const apiTargets = validation?.targets;
  const optionalTargets = useMemo(
    () =>
      (apiTargets ?? [])
        .filter((target) => !target.required && !requiredTargets.has(target.key))
        .map((target) => target.key),
    [apiTargets, requiredTargets],
  );
  const targetLabels = useMemo(
    () =>
      Object.fromEntries(
        (apiTargets ?? []).map((target) => [target.key, target.label]),
      ),
    [apiTargets],
  );
  const targets = useMemo(() => {
    const optional = new Set(optionalTargets);
    return Array.from(
      new Set([
        ...(apiTargets ?? [])
          .filter((target) => target.required)
          .map((target) => target.key),
        ...requiredTargets,
        ...Object.keys(columnMap),
      ]),
    )
      .filter((target) => !optional.has(target))
      .sort((left, right) => left.localeCompare(right));
  }, [apiTargets, columnMap, optionalTargets, requiredTargets]);
  const missingRequired = validation?.missing_required ?? [];
  const unknownColumns = validation?.unknown_columns ?? [];
  const conflicts = useMemo(
    () => validation?.conflicts ?? [],
    [validation?.conflicts],
  );
  const conflictingTargets = useMemo(
    () => new Set(conflicts.flatMap((conflict) => conflict.targets)),
    [conflicts],
  );
  const selectedSavedMapping = matchingSavedMappings.find(
    (mapping) => mapping.id === selectedMappingId,
  );
  const usesSavedMappingAsIs =
    selectedSavedMapping !== undefined &&
    selectedSavedMapping.tax_convention === taxConvention &&
    mapsEqual(selectedSavedMapping.column_map, columnMap);
  const buyerWithoutMapping =
    !canSaveMapping &&
    mappingsQuery.isSuccess &&
    matchingSavedMappings.length === 0;
  const canStart =
    taxConvention !== null &&
    (canSaveMapping || usesSavedMappingAsIs) &&
    validation?.ok === true &&
    !validationQuery.isPending &&
    !isStarting;

  const handleTemplateChange = (next: Template): void => {
    setTemplate(next);
    setColumnMap({});
    setTaxConvention(null);
    setSelectedMappingId("");
    setSuggested(false);
    setTemplateRequiredTargets([]);
    setMappingName(templateName(next));
    setStartError(null);
  };

  const handleSavedMappingChange = (mappingId: string): void => {
    setSelectedMappingId(mappingId);
    setStartError(null);
    if (mappingId === "") {
      setColumnMap({});
      setSuggested(false);
      return;
    }
    const mapping = matchingSavedMappings.find(
      (candidate) => candidate.id === mappingId,
    );
    if (mapping === undefined) return;
    setColumnMap({ ...mapping.column_map });
    setMappingName(mapping.name);
    setTaxConvention(null);
    setSuggested(true);
  };

  const createOrReuseMapping = async (): Promise<ImportMapping> => {
    if (taxConvention === null) {
      throw new Error("Choose a tax convention before starting the import");
    }

    const selectedMapping = matchingSavedMappings.find(
      (mapping) => mapping.id === selectedMappingId,
    );
    if (
      selectedMapping !== undefined &&
      selectedMapping.tax_convention === taxConvention &&
      mapsEqual(selectedMapping.column_map, columnMap)
    ) {
      return selectedMapping;
    }

    const body: ImportMappingCreate = {
      name: mappingName.trim(),
      template,
      column_map: columnMap,
      tax_convention: taxConvention,
    };
    try {
      const response = await apiClient.POST("/import-mappings", { body });
      if (response.data === undefined) {
        throw new Error("No saved mapping returned");
      }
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
      const mapping = await createOrReuseMapping();
      const response = await apiClient.POST("/imports", {
        body: { document_id: documentId, mapping_id: mapping.id },
      });
      if (response.data === undefined) {
        throw new Error("No import run returned");
      }
      clearMappingDraft(documentId);
      await navigate({
        to: "/documents",
        search: { highlight: documentId },
      });
    } catch (error) {
      setStartError(
        error instanceof Error ? error.message : "Import could not start",
      );
    } finally {
      setIsStarting(false);
    }
  };

  if (columnsQuery.isPending) {
    return <div className="p-4 text-xs text-mut">Loading detected columns</div>;
  }
  if (columnsQuery.isError) {
    if (isNotFoundError(columnsQuery.error)) {
      return (
        <NotFoundState
          noun="document"
          backHref="/documents"
          backLabel="Back to documents"
        />
      );
    }
    return (
      <section className="max-w-7xl">
        <a
          className="text-xs text-mut underline hover:text-fg"
          href="/documents"
        >
          Back to documents
        </a>
        <h1 className="mt-4 text-lg font-semibold">Map document</h1>
        <p role="alert" className="mt-2 text-xs text-bad">
          {columnsQuery.error.message}
        </p>
      </section>
    );
  }

  return (
    <div className="max-w-7xl">
      <div className="mb-5 flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="text-lg font-semibold">Map document</h1>
          <p className="mt-1 text-xs text-mut">
            Map detected columns explicitly, then confirm how prices relate to
            tax.
          </p>
        </div>
        <label className="block text-xs">
          <span className="mb-1 block font-semibold">Template</span>
          <select
            aria-label="Template"
            value={template}
            onChange={(event) => {
              const next = event.currentTarget.value;
              if (
                next === "po" ||
                next === "invoice" ||
                next === "item_master"
              ) {
                handleTemplateChange(next);
              }
            }}
            className="border border-line bg-bg px-2 py-1 text-xs text-fg"
          >
            {TEMPLATES.map((option) => (
              <option key={option.value} value={option.value}>
                {option.label}
              </option>
            ))}
          </select>
        </label>
      </div>

      {mappingsQuery.isError ? (
        <p className="mb-4 text-xs text-bad">{mappingsQuery.error.message}</p>
      ) : null}

      {buyerWithoutMapping ? (
        <p role="alert" className="mb-5 text-xs text-warn">
          An admin must save a mapping for this file type. Ask an admin to map
          this file once; you can then import with that mapping.
        </p>
      ) : null}

      {matchingSavedMappings.length > 0 ? (
        <label className="mb-5 block max-w-md text-xs">
          <span className="mb-1 block font-semibold">
            Saved mapping with matching columns
          </span>
          <select
            aria-label="Saved mapping"
            value={selectedMappingId}
            onChange={(event) => {
              handleSavedMappingChange(event.currentTarget.value);
            }}
            className="w-full border border-line bg-bg px-2 py-1 text-xs text-fg"
          >
            <option value="">Do not use a saved mapping</option>
            {matchingSavedMappings.map((mapping) => (
              <option key={mapping.id} value={mapping.id}>
                {mapping.name}
              </option>
            ))}
          </select>
        </label>
      ) : null}

      <form onSubmit={(event) => void handleStart(event)}>
        <div className="grid grid-cols-1 gap-5 xl:grid-cols-[minmax(0,1.3fr)_minmax(24rem,1fr)]">
          <section className="min-w-0">
            <div className="mb-2 flex items-baseline justify-between gap-3">
              <h2 className="text-xs font-semibold">Detected columns</h2>
              <span className="text-[10px] text-mut">
                {columns.length} columns
              </span>
            </div>
            <SamplePreview columns={columns} sample={sample} />
          </section>

          <section className="min-w-0">
            <ColumnMapper
              columns={columns}
              targets={targets}
              optionalTargets={optionalTargets}
              labels={targetLabels}
              requiredTargets={requiredTargets}
              columnMap={columnMap}
              suggested={suggested}
              invalidTargets={conflictingTargets}
              readOnly={!canSaveMapping}
              onChange={(next) => {
                setColumnMap(next);
                setStartError(null);
              }}
            />
            {suggested ? (
              <p className="mt-2 text-xs text-warn">
                Suggested mapping shown. Clicking Start confirms it for this
                import.
              </p>
            ) : null}
          </section>
        </div>

        <section className="mt-5 max-w-3xl">
          <TaxConventionChoice
            value={taxConvention}
            onChange={(next) => {
              setTaxConvention(next);
              setStartError(null);
            }}
          />
          {validationQuery.isPending ? (
            <p className="mt-3 text-xs text-mut" role="status">
              Checking mapping
            </p>
          ) : null}
          {validationQuery.isError ? (
            <p className="mt-3 text-xs text-bad" role="alert">
              {validationQuery.error.message}
            </p>
          ) : null}
          {missingRequired.length > 0 ? (
            <div className="mt-3 text-xs text-bad" role="alert">
              <p>Missing required targets:</p>
              <ul className="mt-1 list-disc pl-5">
                {missingRequired.map((target) => (
                  <li key={target}>{target}</li>
                ))}
              </ul>
            </div>
          ) : null}
          {unknownColumns.length > 0 ? (
            <div className="mt-3 text-xs text-bad" role="alert">
              Unknown columns: {unknownColumns.join(", ")}
            </div>
          ) : null}
          {conflicts.map((conflict) => (
            <p
              key={conflict.column}
              className="mt-3 text-xs text-bad"
              role="alert"
            >
              {conflict.column} is mapped to {conflict.targets.join(" and ")};
              each value needs its own column.
            </p>
          ))}
          {validation?.warnings.map((warning) => (
            <p key={warning} className="mt-3 text-xs text-warn">
              {warning}
            </p>
          ))}
          {!canSaveMapping &&
          selectedSavedMapping !== undefined &&
          taxConvention !== null &&
          !usesSavedMappingAsIs ? (
            <p className="mt-3 text-xs text-warn">
              The saved mapping uses the{" "}
              {selectedSavedMapping.tax_convention.replace("_", " ")} tax
              convention. Only an admin can save a different one.
            </p>
          ) : null}
          {taxConvention === null ? (
            <p className="mt-3 text-xs text-warn">
              Choose a tax convention to continue.
            </p>
          ) : null}
        </section>

        {buyerWithoutMapping ? null : (
        <section className="mt-5 max-w-md">
          {canSaveMapping ? (
          <label className="block text-xs">
            <span className="mb-1 block font-semibold">Mapping name</span>
            <input
              type="text"
              value={mappingName}
              onChange={(event) => {
                setMappingName(event.currentTarget.value);
              }}
              className="w-full border border-line bg-bg px-2 py-1 text-xs text-fg"
            />
          </label>
          ) : null}
          {startError ? (
            <p className="mt-2 text-xs text-bad" role="alert">
              {startError}
            </p>
          ) : null}
          <button
            type="submit"
            disabled={!canStart}
            className="mt-4 border border-fg px-3 py-2 text-xs font-semibold disabled:cursor-not-allowed disabled:border-line disabled:text-dim"
          >
            {isStarting ? "Starting import" : "Start import"}
          </button>
        </section>
        )}
      </form>
    </div>
  );
}

function templateName(template: Template): string {
  if (template === "po") return "Purchase order mapping";
  if (template === "invoice") return "Invoice mapping";
  return "Item master mapping";
}

function mapsEqual(
  left: Readonly<Record<string, string>>,
  right: Readonly<Record<string, string>>,
): boolean {
  const leftEntries = Object.entries(left).sort(([a], [b]) =>
    a.localeCompare(b),
  );
  const rightEntries = Object.entries(right).sort(([a], [b]) =>
    a.localeCompare(b),
  );
  if (leftEntries.length !== rightEntries.length) return false;
  return leftEntries.every(
    ([target, source], index) =>
      rightEntries[index] !== undefined &&
      rightEntries[index][0] === target &&
      rightEntries[index][1] === source,
  );
}
