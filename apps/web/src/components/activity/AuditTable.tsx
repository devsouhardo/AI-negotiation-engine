import type { ReactElement } from "react";

import type { components } from "@/api/types";
import { buttonClass } from "@/components/ui/button";
import { EmptyState } from "@/components/ui/states";

import { DebouncedInput } from "./DebouncedInput";
import { formatTenantDateTime, useTenantTimezone } from "@/lib/tenantTime";

type AuditRow = components["schemas"]["AuditOut"];

export type AuditFilter = {
  entity_type?: string;
  entity_id?: string;
};

/** The audit tab's filter comes from the URL so other screens can deep link
 *  (`/activity?tab=audit&entity_type=negotiation&entity_id=<id>`). */
export function auditFilterFromSearch(
  search: Record<string, unknown>,
): AuditFilter {
  const filter: AuditFilter = {};
  if (typeof search.entity_type === "string" && search.entity_type !== "")
    filter.entity_type = search.entity_type;
  if (typeof search.entity_id === "string" && search.entity_id !== "")
    filter.entity_id = search.entity_id;
  return filter;
}

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

/** The API takes only a whole entity id; a partial one is never sent. */
export function isEntityId(value: string): boolean {
  return UUID.test(value.trim());
}

/** Drop a key instead of writing `undefined` (exactOptionalPropertyTypes). */
export function withFilterValue(
  filter: AuditFilter,
  key: keyof AuditFilter,
  value: string,
): AuditFilter {
  const entityType = key === "entity_type" ? value : (filter.entity_type ?? "");
  const entityId = key === "entity_id" ? value : (filter.entity_id ?? "");
  const next: AuditFilter = {};
  if (entityType !== "") next.entity_type = entityType;
  if (entityId !== "") next.entity_id = entityId;
  return next;
}

function diff(value: Record<string, unknown> | null): string {
  if (value === null) return "";
  // Ids inside a snapshot read as "id", not a UUID a person cannot use (#621).
  return JSON.stringify(value, null, 1)
    .replace(/\n\s*/g, " ")
    .replace(/[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}/gi, "id");
}

export type AuditTableProps = {
  /** `undefined` until a page has loaded: the filters stay usable and the caller shows the wait or the error. */
  rows: AuditRow[] | undefined;
  filter: AuditFilter;
  onFilter: (filter: AuditFilter) => void;
};

export function AuditTable({
  rows,
  filter,
  onFilter,
}: AuditTableProps): ReactElement {
  const timezone = useTenantTimezone();
  return (
    <div>
      <div className="mb-3 flex flex-wrap gap-3 text-xs">
        <DebouncedInput
          label="Entity type"
          value={filter.entity_type ?? ""}
          onCommit={(value) => {
            onFilter(withFilterValue(filter, "entity_type", value.trim()));
          }}
        />
        <DebouncedInput
          label="Entity id"
          value={filter.entity_id ?? ""}
          accept={isEntityId}
          hint="enter the full id"
          onCommit={(value) => {
            onFilter(withFilterValue(filter, "entity_id", value.trim()));
          }}
          className="font-mono"
        />
      </div>
      {rows === undefined ? null : rows.length === 0 ? (
        filter.entity_type !== undefined || filter.entity_id !== undefined ? (
          <EmptyState
            title="No audit rows match."
            reason="Nothing was recorded for this record, or the type or id above is off."
            actions={
              <button
                type="button"
                className={buttonClass("secondary", "sm")}
                onClick={() => {
                  onFilter({});
                }}
              >
                Clear filters
              </button>
            }
          />
        ) : (
          <EmptyState
            title="Nothing recorded yet."
            reason="Every AI run, tool call, decision and approval is written here as it happens."
          />
        )
      ) : (
        <div
          className="overflow-x-auto"
          tabIndex={0}
          aria-label="Audit log"
        >
          {/* Focusable so a keyboard can scroll the table sideways (axe scrollable-region-focusable). */}
          <table className="w-full text-xs">
            <thead>
              <tr className="text-left text-mut">
                <th className="py-1 pr-3 font-normal">Time</th>
                <th className="py-1 pr-3 font-normal">Actor</th>
                <th className="py-1 pr-3 font-normal">Action</th>
                <th className="py-1 pr-3 font-normal">Entity</th>
                <th className="py-1 font-normal">Before / after</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((row) => (
                <tr
                  key={row.id}
                  data-testid={`audit-row-${row.id}`}
                  className="border-t border-line/60 align-top"
                >
                  <td className="py-1.5 pr-3 whitespace-nowrap text-mut">
                    {formatTenantDateTime(row.created_at, timezone)}
                  </td>
                  <td className="py-1.5 pr-3">{row.actor_type}</td>
                  <td className="py-1.5 pr-3 font-mono">{row.action}</td>
                  <td className="py-1.5 pr-3 text-dim">
                    <span className="font-mono">{row.entity_type}</span>
                    {row.entity_name === null ? null : row.entity_link === null ? (
                      <span className="ml-1 text-fg">{row.entity_name}</span>
                    ) : (
                      <a className="ml-1 text-fg underline" href={row.entity_link.href}>
                        {row.entity_name}
                      </a>
                    )}
                  </td>
                  <td className="py-1.5 font-mono text-dim break-all">
                    {row.before === null ? null : (
                      <div>before {diff(row.before)}</div>
                    )}
                    {row.after === null ? null : (
                      <div>after {diff(row.after)}</div>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
